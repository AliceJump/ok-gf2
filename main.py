if __name__ == '__main__':
    from src.launcher_compat import prepare_startup

    prepare_startup()

    from ok import OK
    from src.config import config
    from src.tasks.daily.config_migration import migrate_daily_configs

    migrate_daily_configs(config.get('config_folder', 'configs'))
    app = OK(config)
    app.start()
