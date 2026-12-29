"""
What a run of ParticleFarm came to, for the player: one line for each camp and one at the end
"""
from collections import Counter

# key: (Chinese, English). In the order of the line at the end
ENDS = {
    'win': ('打赢', 'won'),
    'one': ('打掉一只', 'one kibo beaten'),
    'unread': ('名牌没认准（怕误打特殊奇波），没有出手',
               'a name plate was not surely read (it may be a special kibo), not attacked'),
    'late': ('认出来了，但没等到能出手的时候', 'its kibo were read, the time was over before a safe attack'),
    'missed': ('出手了，没打起来', 'attacked, no fight began'),
    'hidden': ('锁定到了，但一直看不到名牌', 'something was locked on, no name plate was seen'),
    'empty': ('没看到奇波', 'nobody there'),
    'other': ('这里是别的奇波', 'other kibo stand there'),
    'special': ('附近有特殊奇波，避开', 'a special kibo was near, kept away'),
    'left': ('附近有别的奇波或头目，离开', 'left because of another kibo or an elite'),
    'lost': ('打不过或超时', 'not won in time, or fled'),
}
UNREAD = 'a plate not read', 'quiet after a plate not read'
OWN = 'its own', 'its own, read before', 'its own, another one locked on'


def camp_end(result, why=None, attacks=0, elsewhere=False, fell=False, own=False):
    """
    Args:
        result (str): Of the visit, as particle_stop() counts it
        why (dict[str, int]): {particle_why(): looks} before the fight
        attacks (int): Bursts of attacks that were to start a fight
        elsewhere (bool): If the camp is not here
        fell (bool): If one of its kibo fell and the camp is not won
        own (bool): If one of its kibo was read

    Returns:
        str: Key of ENDS
    """
    why = why or {}
    if result == 'win':
        return 'win'
    if fell:
        return 'one'
    if result == 'special':
        return 'special'
    if result in ('left', 'avoid', 'shiny', 'unproven'):
        return 'left'
    if result != 'none':
        return 'lost'
    if attacks:
        return 'missed'
    if elsewhere:
        return 'other'
    if any(why.get(key) for key in UNREAD):
        return 'late' if own else 'unread'
    if any(why.get(key) for key in OWN):
        return 'late'
    return 'hidden' if why.get('locked on, no plate') else 'empty'


def camp_line(name, end, seconds):
    zh, en = ENDS[end]
    return f'{name}：{zh}，{seconds:.0f} 秒 / {en}, {seconds:.0f}s'


def run_line(ends):
    """
    Args:
        ends (Counter): {key of ENDS: camps}

    Returns:
        str: '' without a camp
    """
    ends = Counter(ends)
    if not ends.total():
        return ''
    keys = [key for key in ENDS if ends[key]]
    zh = '，'.join(f'{ends[key]} 个{ENDS[key][0]}' for key in keys)
    en = ', '.join(f'{ends[key]} {ENDS[key][1]}' for key in keys)
    return f'去了 {ends.total()} 个营地：{zh} / {ends.total()} camps: {en}'
