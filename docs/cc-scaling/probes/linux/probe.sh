# What this Linux already has; installs nothing.
nproc; free -g | head -2; df -h /tmp | tail -1; git --version; sysctl -n kernel.yama.ptrace_scope 2>/dev/null
ls -d ~/.local/bin/python3* ~/.cache/uv ~/.local/bin/uv 2>/dev/null
find / -xdev \( -name "tracer*.so" -path "*coverage*" -o -type d -name "pytest_gremlins" -o -type d -name "hypothesis" \) -not -path "/proc/*" 2>/dev/null | head -20
