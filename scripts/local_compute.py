"""Fresh local CPU capacity and one-thread-per-rank plans. Never pin the caller."""
import os
from pathlib import Path
import struct


def available_memory():
    """Read current free physical memory, not total installed memory."""
    if os.name == 'nt':
        import ctypes as c

        class MemoryStatus(c.Structure):
            _fields_ = [('length', c.c_uint32), ('load', c.c_uint32),
                        ('total', c.c_uint64), ('free', c.c_uint64),
                        ('other', c.c_uint64 * 5)]
        status = MemoryStatus()
        status.length = c.sizeof(status)
        if c.WinDLL('kernel32').GlobalMemoryStatusEx(c.byref(status)):
            return status.free
    else:
        try:
            free = os.sysconf('SC_AVPHYS_PAGES') * os.sysconf('SC_PAGE_SIZE')
            if free > 0:
                return free
        except (OSError, ValueError, AttributeError):
            pass
    return None


def validate_grid(nx, ny):
    """Bound local runs by actual MPI indexing and current working memory.

    The largest 2-D model uses two D2Q9+D2Q5 buffers, halos (up to two
    extra columns per four), two copies of the final fields, and MPI buffers.
    """
    if type(nx) is not int or type(ny) is not int or min(nx,ny) < 4:
        raise ValueError('网格宽、高均须为至少 4 的整数。')
    if nx * ny > (2**31-1)//4:
        raise ValueError('网格超出 MPI 32 位场数据收集的索引范围，请减小网格。')
    needed = 448 * nx * ny
    free = available_memory()
    if free is not None and needed > free:
        raise ValueError(f'网格预计需 {needed/2**20:.1f} MiB，当前仅有 {free/2**20:.1f} MiB 可用。请释放内存或减小网格。')
    return nx, ny


def _windows_cores(data, group, mask, width):
    """Count RelationProcessorCore records, intersecting their native GROUP_AFFINITYs."""
    header = struct.Struct('<II22xH')  # Relationship, Size, 22 bytes of flags/reserved, GroupCount
    affinity = struct.Struct('<QH6x' if width == 8 else '<IH6x')
    offset = total = allowed = 0
    while offset < len(data):
        if offset + header.size > len(data):
            raise ValueError('Incomplete CPU record')
        kind, size, count = header.unpack_from(data, offset)
        if (kind != 0 or count < 1 or size < header.size + count * affinity.size
                or offset + size > len(data)):
            raise ValueError('Invalid CPU topology')
        total += 1
        for i in range(count):
            bits, index = affinity.unpack_from(data, offset + header.size + i * affinity.size)
            if index == group and bits & mask:
                allowed += 1
                break
        offset += size
    if not allowed:
        raise ValueError('No CPU in affinity mask')
    return total, allowed


def _windows_topology():
    import ctypes as c

    class GroupAffinity(c.Structure):
        _fields_ = [('mask', c.c_size_t), ('group', c.c_ushort), ('reserved', c.c_ushort * 3)]

    kernel = c.WinDLL('kernel32', use_last_error=True)
    # Restrict multi-group machines to the current processor group. Flattening mask
    # bits from different groups would incorrectly count SMT siblings as extra cores.
    current = GroupAffinity()
    kernel.GetCurrentThread.restype = c.c_void_p
    thread_affinity = kernel.GetThreadGroupAffinity
    thread_affinity.argtypes = [c.c_void_p, c.POINTER(GroupAffinity)]
    if not thread_affinity(kernel.GetCurrentThread(), c.byref(current)) or not current.mask:
        raise c.WinError(c.get_last_error())
    available = current.mask.bit_count()
    query = kernel.GetLogicalProcessorInformationEx
    query.argtypes = [c.c_int, c.c_void_p, c.POINTER(c.c_uint32)]
    size = c.c_uint32()
    query(0, None, c.byref(size))  # RelationProcessorCore
    if not size.value:
        return available, None, None
    buf = c.create_string_buffer(size.value)
    if not query(0, buf, c.byref(size)):
        return available, None, None
    try:
        physical, usable = _windows_cores(buf.raw[:size.value], current.group, current.mask,
                                          c.sizeof(c.c_size_t))
    except ValueError:
        return available, None, None
    return available, physical, usable


def _topology():
    if os.name == 'nt':
        return _windows_topology()
    if not hasattr(os, 'sched_getaffinity'):
        return getattr(os, 'process_cpu_count', os.cpu_count)(), None, None
    affinity = os.sched_getaffinity(0)
    try:
        # Linux exposes the same list for all hardware threads of a physical core.
        cores = {int(path.name[3:]): (path/'topology/thread_siblings_list').read_text().strip()
                 for path in Path('/sys/devices/system/cpu').glob('cpu[0-9]*')
                 if path.name[3:].isdigit()}
        if affinity.issubset(cores) and all(cores.values()):
            return len(affinity), len(set(cores.values())), len({cores[i] for i in affinity})
    except OSError:
        pass
    return len(affinity), None, None


def cpu_info():
    """Report system counts separately from currently schedulable capacity."""
    logical = os.cpu_count() or 1
    try:
        available, physical, usable = _topology()
    except (OSError, AttributeError, ImportError):
        available, physical, usable = 1, None, None
    available = max(1, min(logical, available or 1))
    if physical is None or physical > logical or not usable:
        # Unknown SMT layout: don't present the estimate as detected physical cores.
        physical, usable = None, max(1, available // 2)
    return dict(physical=physical, logical=logical, available=available,
                usable=min(available, usable))


def plan(nx, ny, processes=0, *, cpu=None):
    """Pick an x-stripe count, allowing explicit overrides within the hard limits."""
    if type(nx) is not int or type(ny) is not int or nx < 4 or ny < 1:
        raise ValueError('网格尺寸须为整数，至少 4 列、1 行。')
    cpu = cpu_info() if cpu is None else dict(cpu)
    logical, available, usable = (cpu.get(k) for k in ('logical', 'available', 'usable'))
    physical = cpu.get('physical')
    if (any(type(n) is not int for n in (logical, available, usable))
            or not 1 <= usable <= available <= logical
            or physical is not None and (type(physical) is not int or not usable <= physical <= logical)):
        raise ValueError('可用核心数与处理器信息不一致，请重新检测。')
    limit = min(usable, nx // 4)
    if type(processes) is not int or not 0 <= processes <= limit:
        raise ValueError(f'进程数须为 0（自动）或 1 至 {limit} 的整数。')
    # Leave one physical core for foreground applications where possible.
    # 4096 cells/rank is a starting heuristic, not a measured optimum.
    target = max(1, nx * ny // 4096)
    recommended = min(limit, max(1, usable - 1), target)
    reason = ('按可用物理核计' if physical is not None else '物理核数未知，按可用线程保守估算')
    reason += '，自动模式至少预留 1 核' if usable > 1 else '，只用 1 个进程'
    if target < max(1, usable - 1) and target <= limit:
        reason += '，小网格减少进程间通信'
    if processes:
        reason = f'手动指定 {processes} 个进程，自动推荐 {recommended} 个'
    return dict(cpu=cpu, processes=processes or recommended, recommended=recommended,
                max_processes=limit, auto=processes == 0, reason=reason + '。')
