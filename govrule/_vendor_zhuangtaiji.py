# -*- coding: utf-8 -*-
"""内嵌的 zhuangtaiji 平面状态机（vendored）。

来源：zhuangtaiji 1.1.1，MIT License，Copyright (c) 2026 siwpan。
归档：``D:\\projects\\_archived\\zhuangtaiji``；退役记录见
``D:\\projects\\repos\\allin\\tools\\archive\\retired\\zhuangtaiji-RETIRE.md``
（退役前 HEAD ``c796809``）。

为什么内嵌：状态机已冻结、不再演进。继续通过 PyPI 依赖引入，会把一份不再更新的
外部包变成 govrule 的运行时前置；备份源码随仓内嵌后，行为可审计、可复现，也不再
受上游发版节奏影响。

与上游的差异：只保留 govrule ``order`` 实际使用的平面 FSM 核心；
层次状态机、全局注册表、UI/Web 外壳均未纳入。``guards`` / ``actions`` 改为
实例参数，避免把进程级全局状态带进判据仓。

MIT License

Copyright (c) 2026 siwpan

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Optional

__all__ = ["GenericStateMachine"]


class GenericStateMachine:
    """配置驱动的平面有限状态机（fail-loud，非法迁移不改变状态）。

    配置形状与上游一致::

        {
          "state_machines": {
            "order": {
              "initial": "draft",
              "states": {
                "draft": {"transitions": {"approve": "approved"}},
                "approved": {"transitions": {}},
              },
            }
          }
        }

    转移值支持两种写法：``"target_state"`` 或
    ``{"target": "target_state", "guard": "guard_name"}``。
    以 ``#`` 开头的 target 表示内部转移：执行动作但不离开当前状态。
    """

    def __init__(self, machine_name: str, full_config: dict,
                 on_action: Optional[Callable] = None,
                 guards: Optional[dict] = None,
                 actions: Optional[dict] = None):
        if "state_machines" not in full_config:
            raise ValueError('配置缺少 "state_machines" 段')
        config = full_config["state_machines"].get(machine_name)
        if not config:
            raise ValueError(f"找不到状态机配置: {machine_name}")

        # load 期结构校验：把「首次 trigger 才抛裸 KeyError」提前到装配阶段。
        states = config.get("states")
        if not isinstance(states, dict) or not states:
            raise ValueError(f"状态机 {machine_name!r} 缺少 states 段或为空")
        initial = config.get("initial")
        if initial not in states:
            raise ValueError(
                f"状态机 {machine_name!r} 的 initial={initial!r} 不是合法状态；"
                f"可用：{sorted(states)}")
        for sid, spec in states.items():
            if not isinstance(spec, dict):
                raise ValueError(
                    f"状态机 {machine_name!r} 的状态 {sid!r} 配置不是映射")
            trans = spec.get("transitions") or {}
            if not isinstance(trans, dict):
                raise ValueError(
                    f"状态机 {machine_name!r}.states.{sid}.transitions 不是映射")
            for ev, tgt in trans.items():
                if isinstance(tgt, dict):
                    tgt_state = tgt.get("target")
                elif isinstance(tgt, str):
                    tgt_state = tgt
                else:
                    tgt_state = None
                # 内部转移（"#..."）指向动作而非状态，跳过校验。
                if isinstance(tgt_state, str) and tgt_state.startswith("#"):
                    continue
                if not isinstance(tgt_state, str) or tgt_state not in states:
                    raise ValueError(
                        f"状态机 {machine_name!r}.states.{sid}.transitions.{ev} 的 "
                        f"target={tgt_state!r} 不存在；可用：{sorted(states)}")

        self.name = machine_name
        self.states = states
        self.current_state_id = initial
        self.on_action = on_action
        self._guard_overrides = dict(guards) if isinstance(guards, dict) else {}
        self._actions = dict(actions) if isinstance(actions, dict) else {}
        self.history: list[dict] = []

        # 进入初始状态时触发 on_enter。
        self._invoke_action("enter", self.current_state_id, context={})

    # ---------- 守卫 ----------
    @property
    def guards(self) -> dict:
        """当前生效的守卫表（实例级副本，修改它不影响转移判定）。"""
        return dict(self._guard_overrides)

    # ---------- 事件驱动 ----------
    def trigger(self, event_name: str, context: Optional[dict] = None):
        """触发事件，执行状态转移。

        返回 ``(new_state_id, content)``；非法迁移返回 ``(None, reason)``，
        且当前状态与 history 均不改变。
        """
        context = context or {}
        current = self.states.get(self.current_state_id, {})
        transitions = current.get("transitions", {})

        target = transitions.get(event_name)
        if target is None:
            return None, f"状态 [{self.current_state_id}] 不支持事件 [{event_name}]"

        if isinstance(target, str):
            target_state_id = target
            guard_name = None
        elif isinstance(target, dict):
            target_state_id = target.get("target")
            guard_name = target.get("guard")
        else:
            return None, "转移配置格式错误"

        # 内部转移：target 以 "#" 开头表示原地执行动作但不离开状态。
        if isinstance(target_state_id, str) and target_state_id.startswith("#"):
            real = target_state_id[1:]
            self._invoke_action("internal", self.current_state_id,
                                extra={"event": event_name, "to": real})
            content = self.states[self.current_state_id].get("content", "无内容")
            return self.current_state_id, content

        # 守卫 fail-closed：查不到即拒绝，绝不静默放行。
        if guard_name:
            guard_fn = self.guards.get(guard_name)
            if guard_fn is None:
                return None, (f"Guard [{guard_name}] 未注册：转移被拒绝。"
                              f"请在构造时传入 guards={{{guard_name!r}: fn}}")
            if not callable(guard_fn):
                return None, (f"Guard [{guard_name}] 不是可调用对象"
                              f"（实为 {type(guard_fn).__name__}）：转移被拒绝")
            if not guard_fn(context):
                return None, f"Guard [{guard_name}] 条件不满足"

        self._invoke_action("exit", self.current_state_id, context=context)
        old_state = self.current_state_id
        self.current_state_id = target_state_id

        self.history.append({
            "from": old_state,
            "event": event_name,
            "to": target_state_id,
            "time": time.time(),
        })

        self._invoke_action("enter", self.current_state_id, context=context)
        self._invoke_action("transition", self.current_state_id,
                            extra={"from": old_state, "event": event_name})

        content = self.states[self.current_state_id].get("content", "无内容")
        return self.current_state_id, content

    def can_trigger(self, event_name: str) -> bool:
        """检查当前状态是否支持某个事件。"""
        current = self.states.get(self.current_state_id, {})
        transitions = current.get("transitions", {})
        return event_name in transitions

    # ---------- 属性 ----------
    @property
    def current_content(self):
        return self.states[self.current_state_id].get("content", "")

    @property
    def available_events(self) -> list[str]:
        current = self.states.get(self.current_state_id, {})
        return list(current.get("transitions", {}).keys())

    def get_state_info(self) -> dict:
        state = self.states.get(self.current_state_id, {})
        return {
            "id": self.current_state_id,
            "content": state.get("content", ""),
            "on_enter": state.get("on_enter", ""),
            "on_exit": state.get("on_exit", ""),
            "available_events": self.available_events,
        }

    def get_history(self, limit: int = 20) -> list[dict]:
        return self.history[-limit:]

    # ---------- 内部 ----------
    def _invoke_action(self, action_type: str, state_id: str,
                       extra: Optional[dict] = None,
                       context: Optional[dict] = None) -> None:
        context = context or {}
        state = self.states.get(state_id, {})
        description = state.get(f"on_{action_type}", "")

        action_fn = self._actions.get(description)
        if callable(action_fn):
            try:
                action_fn(context, {"state": state_id, "type": action_type,
                                    "extra": extra or {}})
            except Exception:
                pass

        if callable(self.on_action):
            detail = {"description": description}
            if extra:
                detail.update(extra)
            self.on_action(action_type, state_id, detail)
