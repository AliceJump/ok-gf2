from importlib.util import find_spec

from ok import Logger, og
from PySide6.QtCore import QObject

logger = Logger.get_logger(__name__)


class Globals(QObject):
    def __init__(self, exit_event):
        super().__init__()
        # 此时 Basic Options 已注册，设置页和延迟启动的 MCP 服务尚未初始化。
        if og.global_config is None or find_spec("mcp") is not None:
            return
        from ok.util.GlobalConfig import ENABLE_MCP_SERVER, basic_options

        option = og.global_config.config_options.get(basic_options.name)
        if option and ENABLE_MCP_SERVER in (option.config_type or {}):
            # 发布包不含 MCP SDK；不要让开发环境遗留的开关触发不可用的服务。
            option.config_type[ENABLE_MCP_SERVER] = {**option.config_type[ENABLE_MCP_SERVER], "hidden": True}
            og.global_config.get_config(basic_options)[ENABLE_MCP_SERVER] = False


if __name__ == "__main__":
    glbs = Globals(exit_event=None)
