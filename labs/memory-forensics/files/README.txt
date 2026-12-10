Memory forensics - evidence

  fs01.mem    The memory of the file server fs01, 512 MB, taken at 0213 UTC on 28 JAN 2027
              while the machine was still running. It is a QEMU ELF core: Volatility reads
              it as it is.
  symbols/    The symbol table Volatility needs for this machine's exact kernel
              (Ubuntu 22.04, 5.15.0-190-generic). Pass the directory with -s.

Both are read-only and the same for everybody. Anything Volatility writes - its cache, and
any memory you dump out of a process - goes in your home directory.

  cd here, then:   vol -q -s symbols -f fs01.mem linux.pslist 2>/dev/null

The first plugin you run takes two to three minutes while Volatility works out which
kernel this is. Every one after it takes about ten seconds.
