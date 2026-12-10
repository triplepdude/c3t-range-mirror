Cryptography II - evidence directory

Most of tonight is worked against your box. These files are the warm-up and
two starting points.

  README.txt        this file
  intercepts/       ten files, one from each of ten sites. Every site sent
                    headquarters the same picture on the same day, encrypted
                    with AES-128 under a key of its own. Nine of them used
                    CBC. One used ECB. The picture is 64 pixels wide and a
                    pixel is sixteen bytes, so one pixel is one AES block.
  ecb_start.py      a starting point for the byte-at-a-time attack on
                    /ecb/encrypt
  oracle_start.py   a starting point for the padding oracle on /padding/check
                    In both, the requests are written. The loop that asks
                    the questions is yours.

This directory is read-only. Copy a script to your home directory before you
change it:

  mkdir -p ~/crypto2
  cp oracle_start.py ~/crypto2/oracle.py
  python3 ~/crypto2/oracle.py 172.24.7.20        with your own box's address
