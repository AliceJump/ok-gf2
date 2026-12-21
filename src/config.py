import os

from src.interaction.Gf2Interaction import Gf2Interaction
from src.patches import install_startup_patches

version = "dev"
# 不需要修改version, 打包脚本会自动写入版本号

config = {
    "debug": False,
    "locale": "zh_CN",
    "gui": {"type": "qt"},
    "use_gui": True,
    "config_folder": "configs",
    "gui_icon": "icon.png",
    "wait_until_before_delay": 0,
    "wait_until_check_delay": 0,
    "wait_until_settle_time": 0,
    "ocr": {"lib": "onnxocr", "params": {"use_openvino": True, "use_npu": False}},
    "windows": {
        "exe": ["GF2_Exilium.exe"],
        "hwnd_class": "UnityWndClass",
        "interaction": [Gf2Interaction, "Genshin"],
        "capture_method": ["WGC", "BitBlt_RenderFull"],
        "check_hdr": True,
        "force_no_hdr": False,
        "require_bg": True,
    },
    "template_tab": {
        "generate_label_enum": True,
        "label_enum_relative_path": "src/data/FeatureList",
    },
    "start_timeout": 60,
    "window_size": {"width": 1200, "height": 800, "min_width": 600, "min_height": 450},
    "supported_resolution": {
        "min_size": (1280, 720),
    },
    "links": {
        "default": {
            "github": "https://github.com/alicejump/ok-gf2",
            "discord": "https://discord.gg/vVyCatEBgA",
            "sponsor": "https://www.paypal.com/ncp/payment/JWQBH7JZKNGCQ",
            "qq_group": "https://qm.qq.com/q/oKHdK7P8lO",
            "faq": "https://github.com/alicejump/ok-gf2",
        },
        "zh_CN": {
            "github": "https://github.com/alicejump/ok-gf2",
            "discord": "https://discord.gg/vVyCatEBgA",
            "sponsor": "https://afdian.com/a/ok-oldking",
        },
    },
    "screenshots_folder": "screenshots",
    "gui_title": "ok-gf2",
    "template_matching": {
        "coco_feature_json": os.path.join("assets", "coco_annotations.json"),
        "default_horizontal_variance": 0.002,
        "default_vertical_variance": 0.002,
        "default_threshold": 0.8,
    },
    "version": version,
    "my_app": ["src.globals", "Globals"],
    "onetime_tasks": [
        ["src.tasks.daily.DailyRoutineTask", "DailyRoutineTask"],
        ["src.tasks.daily.EventRewardTask", "EventRewardTask"],
        ["src.tasks.daily.WeeklyTask", "WeeklyTask"],
        ["src.tasks.daily.ActivityAreaTask", "ActivityAreaTask"],
        ["src.tasks.daily.NativeLoopTask", "NativeLoopTask"],
        ["src.tasks.daily.EventSupplyTask", "EventSupplyTask"],
        ["src.tasks.daily.CommunityTask", "CommunityTask"],
        ["src.tasks.daily.SupplementalRewardTask", "SupplementalRewardTask"],
        ["src.tasks.daily.PassRewardTask", "PassRewardTask"],
        ["src.tasks.ClearMapTask", "ClearMapTask"],
        ["src.tasks.TestStartGame", "TestStartGame"],
        ["src.tasks.TestTask", "TestTask"],
        ["ok", "DiagnosisTask"],
    ],
}

install_startup_patches(config)
