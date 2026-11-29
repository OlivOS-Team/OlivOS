from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

# APScheduler 通过 importlib.metadata 读取版本与入口点。
datas = copy_metadata('APScheduler', recursive=True) + collect_data_files('pytz') + collect_data_files('tzdata')
# zoneinfo 通过 importlib.resources 动态导入各地区的数据包。
hiddenimports = ['apscheduler.jobstores.memory', 'apscheduler.triggers.date'] + collect_submodules('tzdata')
