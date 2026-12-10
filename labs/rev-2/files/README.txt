Rev II - evidence directory

Five programs and one firmware image. None of them needs the network, and none of them
does anything to your workspace when it runs: each prints a line and exits.

  README.txt     this file
  demo           the worked example. The guide (c3t lab) uses it for every walkthrough
  crackme1       wants a password, and keeps it where strings can see it
  crackme2       wants a password, and checks it one character at a time
  crackme3       wants a license key, and has a branch worth patching
  gdbme          builds its key while it runs and never prints it
  firmware.bin   firmware for a Dunmere DM-200 router, as the vendor ships it

This directory is read-only. Copy everything into your home directory and work there:

  mkdir -p ~/rev-2 && cp * ~/rev-2/ && cd ~/rev-2
