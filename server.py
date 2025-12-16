""" """

import threading
import importlib
import rpyc
import rpyc.utils.helpers
import rpyc.utils.server

from typing import TYPE_CHECKING, Optional

import binaryninja  # type: ignore

from .helpers import (
    info,
    err,
    dbg,
)

from .constants import (
    DEFAULT_HOST_IP,
    DEFAULT_HOST_PORT,
    SERVICE_NAME,
    SETTING_AUTOSTART,
    SETTING_RPYC_HOST,
    SETTING_RPYC_PORT,
)

if TYPE_CHECKING:
    import rpyc.core.protocol


g_ServiceThread: Optional[threading.Thread] = None
g_Server: Optional[rpyc.utils.server.ThreadedServer] = None
__bv: Optional["binaryninja.binaryview.BinaryView"] = None
g_loaded_bvs: list = []  # bvs loaded
g_exec_ns: dict = {}  # namespace stuff


def register_settings() -> None:
    all_settings: dict[str, str] = {
        SETTING_AUTOSTART: f"""{{ "title" : "Auto Start", "description" : "Automatically start {SERVICE_NAME} when Binary Ninja opens", "type" : "boolean", "default" : false, "ignore" : ["SettingsProjectScope", "SettingsResourceScope"]}}""",
        SETTING_RPYC_HOST: f"""{{ "title" : "TCP Listen Host", "description" : "Interface {SERVICE_NAME} should listen", "type" : "string", "default" : "{DEFAULT_HOST_IP}", "ignore" : ["SettingsProjectScope", "SettingsResourceScope"]}}""",
        SETTING_RPYC_PORT: f"""{{ "title" : "TCP Listen Port", "description" : "TCP port {SERVICE_NAME} should listen", "type" : "number", "minValue": 1, "maxValue": 65535,  "default" : {DEFAULT_HOST_PORT}, "ignore" : ["SettingsProjectScope", "SettingsResourceScope"]}}""",
    }

    settings = binaryninja.Settings()
    if not settings.register_group(SERVICE_NAME, SERVICE_NAME):
        raise RuntimeWarning("Failed to register group setting")

    for name, value in all_settings.items():
        if not settings.register_setting(f"{SERVICE_NAME}.{name}", value):
            raise RuntimeWarning(f"Failed to register setting {name}")


class BinjaRpycService(rpyc.Service):
    ALIASES = [
        "binja",
    ]

    def __init__(self, bv):
        self.bv = bv
        return

    def on_connect(self, conn: rpyc.core.protocol.Connection):
        info(f"connect open: {conn}")
        return

    def on_disconnect(self, conn: rpyc.core.protocol.Connection):
        info(f"connection closed: {conn}")
        return

    exposed_binaryninja = binaryninja

    def exposed_bv(self):
        try:
            from binaryninjaui import UIContext
            ctx = UIContext.activeContext()
            if ctx:
                vf = ctx.getCurrentViewFrame()
                if vf:
                    return vf.getCurrentBinaryView()
        except ImportError:
            pass  # UI not available (headless mode)
        return self.bv  # fallback to stored bv

    def exposed_list_open(self):
        global g_loaded_bvs
        result = []
        # ui context
        try:
            from binaryninjaui import UIContext
            seen = set()
            for ctx in UIContext.allContexts():
                vf = ctx.getCurrentViewFrame()
                if vf:
                    bv = vf.getCurrentBinaryView()
                    if bv and bv.file.filename not in seen:
                        seen.add(bv.file.filename)
                        result.append((len(result), bv.file.filename))
        except (ImportError, AttributeError):
            pass
        # loaded bins
        for bv in g_loaded_bvs:
            try:
                fn = bv.file.filename
                if fn and fn not in [r[1] for r in result]:
                    result.append((len(result), fn))
            except:
                pass
        # stored bv, no bins loaded =(
        if not result and self.bv:
            try:
                result.append((0, self.bv.file.filename))
            except:
                pass
        return result

    def exposed_get_open(self, index: int):
        global g_loaded_bvs
        all_bvs = []
        # get ui
        try:
            from binaryninjaui import UIContext
            seen = set()
            for ctx in UIContext.allContexts():
                vf = ctx.getCurrentViewFrame()
                if vf:
                    bv = vf.getCurrentBinaryView()
                    if bv and id(bv) not in seen:
                        seen.add(id(bv))
                        all_bvs.append(bv)
        except (ImportError, AttributeError):
            pass
        # loaded bins
        for bv in g_loaded_bvs:
            if id(bv) not in {id(b) for b in all_bvs}:
                all_bvs.append(bv)
        # fallback
        if not all_bvs and self.bv:
            all_bvs.append(self.bv)
        if 0 <= index < len(all_bvs):
            return all_bvs[index]
        return None

    def exposed_eval(self, cmd):
        global g_exec_ns
        g_exec_ns['binaryninja'] = binaryninja
        g_exec_ns['bv'] = self.exposed_bv()
        return eval(cmd, g_exec_ns)

    def exposed_exec(self, code: str, return_var: str = None):
        """

        server side exec for big stuff

        Example:
            c.root.exec('''
bv = binaryninja.load("/path/to/binary")
bv.update_analysis_and_wait()
result = [f.name for f in bv.functions]
            ''', 'result')
        """
        global g_exec_ns
        # active bv
        current_bv = self.exposed_bv()
        g_exec_ns['binaryninja'] = binaryninja
        g_exec_ns['bv'] = current_bv
        exec(code, g_exec_ns)
        if return_var:
            return g_exec_ns.get(return_var)
        return None

    def exposed_reset_ns(self):
        global g_exec_ns
        g_exec_ns = {}

    def exposed_import_module(self, mod):
        return importlib.import_module(mod)

    def exposed_reload_module(self, mod):
        return importlib.reload(mod)

    def exposed_load(self, path: str, update_analysis: bool = True):
        """Load a binary and optionally wait for analysis - returns BinaryView."""
        global g_loaded_bvs
        bv = binaryninja.load(path)
        if bv:
            if update_analysis:
                bv.update_analysis_and_wait()
            g_loaded_bvs.append(bv)
        return bv


def is_service_started():
    global g_ServiceThread
    return g_ServiceThread is not None


def start_service(host: str, port: int, bv: binaryninja.binaryview.BinaryView) -> None:
    global g_Server, __bv
    g_Server = None
    __bv = bv

    for i in range(1):
        p: int = port + i
        try:
            service = rpyc.utils.helpers.classpartial(BinjaRpycService, bv)

            g_Server = rpyc.utils.server.ThreadedServer(
                service(),
                hostname=host,
                port=p,
                protocol_config={
                    "allow_public_attrs": True,
                    "allow_all_attrs": True,
                    "allow_getattr": True,
                    "allow_setattr": True,
                    "allow_delattr": True,
                    "allow_pickle": True,
                    "sync_request_timeout": None,
                },
            )
            break
        except OSError as e:
            err(f"OSError: {str(e)}")
            g_Server = None

    if not g_Server:
        err("failed to start server...")
        return

    info("server successfully started")
    g_Server.start()
    return


def rpyc_start(bv: Optional[binaryninja.binaryview.BinaryView] = None) -> None:
    global g_ServiceThread
    dbg("Starting background service...")
    settings = binaryninja.Settings()
    host: str = settings.get_string(f"{SERVICE_NAME}.{SETTING_RPYC_HOST}")
    port: int = settings.get_integer(f"{SERVICE_NAME}.{SETTING_RPYC_PORT}")

    g_ServiceThread = threading.Thread(target=start_service, args=(host, port, bv))
    g_ServiceThread.daemon = True
    g_ServiceThread.start()
    info(f"{SERVICE_NAME} successfully started in background")
    # binaryninja.show_message_box(
    #     SERVICE_NAME,
    #     "Service successfully started, you can use any RPyC client to connect to this instance of Binary Ninja",
    #     binaryninja.MessageBoxButtonSet.OKButtonSet,
    #     binaryninja.MessageBoxIcon.InformationIcon,
    # )
    return


def shutdown_service() -> bool:
    if g_Server is None:
        err("Server is not running (Service not started?)")
        return False

    try:
        dbg("Shutting down service")
        g_Server.close()
        info("Service successfully shutdown")
    except Exception as e:
        err(f"Exception: {str(e)}")
        return False
    return True


def stop_service() -> bool:
    """Stopping the service"""
    global g_ServiceThread
    if g_ServiceThread is None:
        err("Thread is None (Service not started?)")
        return False

    dbg("Stopping service thread")
    if shutdown_service():
        g_ServiceThread.join()
        g_ServiceThread = None
        info("Service thread stopped")
    else:
        err("Error while shutting down service")
        return False
    return True


def rpyc_stop(bv: binaryninja.BinaryView):
    "Stopping background service..."
    if not stop_service():
        # binaryninja.show_message_box(
        #     SERVICE_NAME,
        #     "Service successfully stopped",
        #     binaryninja.MessageBoxButtonSet.OKButtonSet,
        #     binaryninja.MessageBoxIcon.InformationIcon,
        # )
        # else:
        binaryninja.show_message_box(
            SERVICE_NAME,
            "An error occured while stopping the service, check logs",
            binaryninja.MessageBoxButtonSet.OKButtonSet,
            binaryninja.MessageBoxIcon.ErrorIcon,
        )

    return
