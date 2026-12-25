"""A task that calls another one leaves the switches of the player alone"""
import ast
from pathlib import Path

ROOT = Path(__file__).parents[2]
# They have no switch, they bring the game and the emulator back
RESTART = {'RestartGame', 'RestartDevice'}


def forced_calls(source):
    """
    Args:
        source (str): Python code

    Returns:
        list[int]: Lines that call a task without force_call=False, which switches a disabled one on for good
    """
    lines = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call) or getattr(node.func, 'attr', '') != 'task_call' or not node.args:
            continue
        name = node.args[0]
        if isinstance(name, ast.Constant) and name.value in RESTART:
            continue
        force = next((k.value for k in node.keywords if k.arg == 'force_call'), None)
        if not (isinstance(force, ast.Constant) and force.value is False):
            lines.append(node.lineno)
    return lines


def test_rule():
    assert forced_calls("config.task_call('Home')") == [1]
    assert forced_calls("config.task_call(task, force_call=True)") == [1]
    assert forced_calls("config.task_call('Home', force_call=False)\nconfig.task_call('RestartGame')") == []


def test_no_task_is_switched_on_by_another():
    found = [f'{file.relative_to(ROOT)}:{line}' for file in sorted((ROOT / 'tasks').rglob('*.py'))
             for line in forced_calls(file.read_text(encoding='utf-8'))]
    assert not found, f'task_call() without force_call=False: {found}'
