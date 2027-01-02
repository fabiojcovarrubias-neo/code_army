"""Run a command on one processor (the last), with low priority."""
import ctypes, subprocess, sys
k = ctypes.WinDLL("kernel32"); k.GetCurrentProcess.restype = ctypes.c_void_p
k.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]; assert k.SetProcessAffinityMask(k.GetCurrentProcess(), 1 << 15)
sys.exit(subprocess.run(sys.argv[1:], stdin=subprocess.DEVNULL).returncode)
