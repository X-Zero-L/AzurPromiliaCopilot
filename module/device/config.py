from alasio.device.config import DeviceConfig as AlasioDeviceConfig


class DeviceConfig(AlasioDeviceConfig):
    """
    The values the device reads from the user config, `Group_Arg` is bound to `config.Group.Arg`
    """

    def __init__(self):
        # Super __init__ sets `self._inited = True` through `__setattr__`, which caches
        # `_device_bind_keys` immediately. Register mod-owned keys BEFORE `super().__init__()`
        # and also drop any stale cached `_device_bind_keys` so `from_config()` binds all of them.
        object.__setattr__(self, 'Game_Platform', 'android')
        object.__setattr__(self, 'Game_PackageName', 'auto')
        object.__setattr__(self, 'Game_CustomPackage', '')
        object.__setattr__(self, 'CloudGame_Provider', 'official')
        object.__setattr__(self, 'CloudGame_CustomUrl', '')
        object.__setattr__(self, 'CloudGame_BrowserPath', 'auto')
        object.__setattr__(self, 'CloudGame_Headless', True)
        object.__setattr__(self, 'CloudGame_Quality', 'raw')
        object.__setattr__(self, 'CloudGame_Fps', '30')
        object.__setattr__(self, 'CloudGame_IdleExit', True)
        object.__setattr__(self, 'Screenshot_Method', 'auto')
        super().__init__()
        self.__dict__.pop('_device_bind_keys', None)
