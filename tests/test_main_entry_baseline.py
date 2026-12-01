"""阶段 0：main.py 当前入口行为基线。

用假 OlivOS.bootAPI.Entity 运行 main.py，锁定无参数/未知参数时传给 Entity 的
参数形态，不启动任何真实组件。
"""

import runpy
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


MAIN_PATH = Path(__file__).resolve().parents[1] / 'main.py'


def _run_main(monkeypatch, argv):
    records = {}

    class FakeEntity:
        def __init__(self, **kwargs):
            records['kwargs'] = kwargs

        def start(self):
            records['started'] = True

    fake_olivos = SimpleNamespace(
        bootAPI=SimpleNamespace(Entity=FakeEntity),
    )
    monkeypatch.setitem(sys.modules, 'OlivOS', fake_olivos)
    monkeypatch.setattr(sys, 'argv', argv)
    runpy.run_path(str(MAIN_PATH), run_name='__main__')
    return records


@pytest.mark.parametrize('extra_args', [[], ['--unknown-flag']])
def test_main_passes_default_config_paths_without_starting_real_components(
        monkeypatch, tmp_path, extra_args):
    monkeypatch.chdir(tmp_path)
    records = _run_main(monkeypatch, ['main.py', *extra_args])

    assert records['kwargs'] == {
        'basic_conf': './conf/basic.json',
        'patch_conf': './conf/config.json',
    }
    assert records['started'] is True


def test_main_does_not_forward_noblock_to_entity_current_behavior(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    records = _run_main(monkeypatch, ['main.py', '--noblock'])

    # 当前 --noblock 由 Entity.start() 自行扫描 sys.argv，main.py 只传两个路径。
    assert records['kwargs'] == {
        'basic_conf': './conf/basic.json',
        'patch_conf': './conf/config.json',
    }
