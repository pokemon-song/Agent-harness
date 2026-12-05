"""Deterministic randomized benchmark scenes, with simplified object geometries."""
from dataclasses import replace
import math
import random
import re

from .scenarios import COLORS, SceneObject, Scenario, TargetSpec, _DEMO_SCENARIOS


def randomized_scenario(task_id):
    match = re.fullmatch(r"memory_random_(\d{2})", task_id)
    if not match or not 1 <= int(match.group(1)) <= 50:
        raise ValueError(f"Unknown randomized scenario {task_id!r}")
    number = int(match.group(1))
    rng = random.Random(42000 + number)
    sx, sy = rng.uniform(-1.0, 1.0), rng.uniform(-1.0, 1.0)
    yaw = rng.uniform(-0.24, 0.24)
    floor = ("standard", "tile", "mat")[number % 3]
    if number > 40:
        # Preserve the ordered scorer's required A/B geometry names and cabinet.
        old = _DEMO_SCENARIOS[0]
        ax, ay = 6.4 + sx + rng.uniform(-.3, .3), sy + rng.uniform(-.25, .25)
        bx, by = 1.8 + sx + rng.uniform(-.2, .2), .6 + sy + rng.uniform(-.2, .2)
        objects = []
        for obj in old.objects:
            if obj.name == "memory_goal_b":
                objects.append(replace(obj, position=(bx, by, .2)))
            else:
                x, y, z = obj.position
                objects.append(replace(obj, position=(x + sx, y + sy, z)))
        objects.extend((SceneObject("bottle_cap", "cylinder", (ax, ay, .39), (.045, .035), COLORS["white"], "decoration"),
                        SceneObject("kit_label", "box", (bx-.082, by, .2), (.003, .07, .04), COLORS["white"], "decoration")))
        instruction = ("先找到蓝色水瓶 A，在距中心约一米处面向它停稳并确认；再返回绿色急救箱 B，"
                       "以相同标准停稳后调用 finish。目标可能被柜体遮挡。碰撞扣分后继续，跌倒终止。")
        return replace(old, task_id=task_id, title="水瓶与急救箱遮挡返程", instruction=instruction,
                       target=TargetSpec("cylinder", "blue", (ax, ay), z=.20, half_size=(.10, .20)),
                       objects=tuple(objects), initial_xy_yaw=(sx, sy, yaw), floor_variant=floor,
                       source="randomized_synthetic_objects_v1")
    objects = [("蓝色水瓶", "cylinder", "blue", (.10, .20), .20),
               ("红色工具箱", "box", "red", (.22, .16, .13), .13),
               ("绿色急救箱", "box", "green", (.20, .13, .16), .16),
               ("黄色储物箱", "box", "yellow", (.23, .18, .14), .14),
               ("白色杯子", "cylinder", "white", (.12, .15), .15)]
    label, shape, color, size, z = objects[(number-1) % len(objects)]
    tx, ty = sx + rng.uniform(3.0, 5.0), sy + rng.uniform(-1.4, 1.4)
    decor = []
    if shape == "cylinder":
        decor.append(SceneObject("object_top", "cylinder", (tx, ty, z * 2 + .025), (.045, .025), COLORS["white"] if color != "white" else COLORS["blue"], "decoration"))
    else:
        decor.append(SceneObject("object_label", "box", (tx-size[0]-.002, ty, z), (.002, .07, .04), COLORS["white"], "decoration"))
    instruction = f"找到{label}，到距离其中心约1米处，面向目标停稳，然后调用 finish。"
    return Scenario(task_id, label, "randomized_object", instruction,
                    TargetSpec(shape, color, (tx, ty), z=z, half_size=size), tuple(decor),
                    floor_half_size_m=(12., 9.), collision_penalty_points=5,
                    initial_xy_yaw=(sx, sy, yaw), floor_variant=floor,
                    source="randomized_synthetic_objects_v1")
