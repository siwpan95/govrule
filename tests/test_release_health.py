"""发版健康：解析与缺口判定（不打网络）。"""

from __future__ import annotations

import pytest

from govrule import release_health as rh


def test_simple_index_distinguishes_yanked_without_reason():
    """`data-yanked` 无值 = 已 yank，没有理由；没有属性 = 正常。把两者混同，
    索引里所有 yank 都会读成正常版本——这个模块就是为了不再靠记忆。"""
    html = (
        '<a href="x#sha256=1" data-yanked>pkg-1.0.0-py3-none-any.whl</a>'
        '<a href="y#sha256=2" data-yanked="坏了">pkg-0.9.0.tar.gz</a>'
        '<a href="z#sha256=3">pkg-0.8.0.tar.gz</a>'
    )
    parser = rh._SimpleIndex()
    parser.feed(html)
    assert parser.links == [
        ("pkg-1.0.0-py3-none-any.whl", ""),
        ("pkg-0.9.0.tar.gz", "坏了"),
        ("pkg-0.8.0.tar.gz", None),
    ]


@pytest.mark.parametrize("filename, expected", [
    ("pkg-1.31.0-py3-none-any.whl", "1.31.0"),
    ("pkg-1.31.0.tar.gz", "1.31.0"),
    ("pkg-2.0.0rc1-cp312-cp312-win_amd64.whl", "2.0.0rc1"),
    ("other-1.0.0.tar.gz", ""),
])
def test_version_from_filename(filename, expected):
    assert rh._version_from_filename(filename, "pkg") == expected


def test_audit_reports_gap_and_stale(monkeypatch):
    monkeypatch.setattr(rh, "project_json", lambda index, package: {
        "info": {"version": "1.1.0"},
        "releases": {
            "1.1.0": [{"yanked": False, "yanked_reason": ""}],
            "1.0.0": [{"yanked": True, "yanked_reason": "坏了"}],
        },
    })
    monkeypatch.setattr(rh, "simple_index", lambda index, package: {
        "1.1.0": {"yanked": False, "reason": "", "files": 1},
        # JSON 说已 yank，simple index 还没有：登记/缓存滞后，要能看见
        "1.0.0": {"yanked": False, "reason": "", "files": 1},
    })
    result = rh.audit("pkg", expect_yanked=["0.9.0", "1.0.0"])
    assert [r["version"] for r in result["rows"]] == ["1.1.0", "1.0.0"]
    assert result["rows"][1]["yanked"] is True
    assert result["stale"] == ["1.0.0"]
    # 1.0.0 虽是 stale，但 JSON 侧已 yank ⇒ 不算缺口；0.9.0 完全没 yank ⇒ 缺口
    assert result["gaps"] == ["0.9.0"]


def test_receipts_only_checked_on_demand(monkeypatch, tmp_path):
    monkeypatch.setattr(rh, "project_json", lambda index, package: {
        "info": {"version": "1.0.0"},
        "releases": {"1.0.0": [{"yanked": False, "yanked_reason": ""}]},
    })
    monkeypatch.setattr(rh, "simple_index", lambda index, package: {})
    monkeypatch.setattr(rh, "_receipt_versions", lambda repo: {"0.9.0"})
    # 不查回执时不给这个字段，免得把「没查」说成「缺回执」
    assert rh.audit("pkg")["without_receipt"] == []
    # 查了、且仓里确实有回执（机制在用）才报缺失：空目录报全量等于没说
    assert rh.audit("pkg", repo=tmp_path)["without_receipt"] == ["1.0.0"]


def test_yank_recipe_states_the_facts():
    text = rh.yank_recipe("pkg", "1.0.0", reason="坏")
    assert "没有 API" in text
    assert "https://pypi.org/manage/project/pkg/releases/" in text
    assert "govrule release audit --package pkg --expect-yanked 1.0.0" in text
    # 这条最容易被误解：yank 拦不住精确 pin，写进输出才算真的讲清
    assert "拦不住精确 pin" in text

def test_busy_days_exposed(monkeypatch):
    """同日 >3 版要出现在结果里：版本号在 PyPI 上永不复用，连发是烧号。

    阈值 3 不是拍的：正常节奏一天一两版，超过就是「改一行发一版」。
    """
    files = lambda day: [{"yanked": False, "yanked_reason": "",
                         "upload_time_iso_8601": f"{day}T00:00:00Z"}]
    monkeypatch.setattr(rh, "project_json", lambda index, package: {
        "info": {"version": "1.4.0"},
        "releases": {
            "1.4.0": files("2026-11-29"),
            "1.3.0": files("2026-11-27"), "1.2.0": files("2026-11-27"),
            "1.1.0": files("2026-11-27"), "1.0.0": files("2026-11-27"),
        },
    })
    monkeypatch.setattr(rh, "simple_index", lambda index, package: {})
    result = rh.audit("pkg")
    assert result["busy_days"] == {"2026-11-27": 4}
