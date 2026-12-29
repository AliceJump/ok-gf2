if __name__ == '__main__':
    from src.launcher_compat import prepare_startup

    prepare_startup()

    from src.config import config
    from ok import OK
    from src.tasks.daily.config_migration import migrate_daily_configs

    migrate_daily_configs(config.get('config_folder', 'configs'))
    config = config
    config["ocr"]["params"]["use_openvino"] = False
    config["profile_name"] = "direct-ml"

    ok = OK(config)
    ok.start()
