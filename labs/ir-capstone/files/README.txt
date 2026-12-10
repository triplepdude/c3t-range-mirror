RIDGELINE LOGISTICS - portal01, the night of 9 FEB 2027

What the on-call engineer handed over. Nothing in it has been cleaned up.

  logs/access.log      the customer portal's own access log
  logs/auth.log        logins, sudo and account changes
  logs/syslog          everything else the machine wrote down
  portal01.pcap        every packet to and from portal01 that night, from the hosting
                       provider's tap
  portal01.mem         portal01's memory, 512 MB, taken at 0341 while it was running
  symbols/             what Volatility needs to read that memory: pass it with -s
  disk/                files copied off portal01's disk afterwards, under the paths they
                       had there. disk/listing.txt gives owner, mode and times for the
                       directories that matter
  report-template.md   the page you will hand in

WHAT WE KNOW

  portal01 is the customer portal: one small web application on port 8080, behind the
  load balancer. Customers track shipments on it. The help desk uses its tools page.
  It was set up on 10 DEC and restarts every night at 0327 after patching, which is
  where the logs begin.

  At 0341 the network sensor reported portal01 holding a connection to an address
  outside Ridgeline, on a port nothing here uses. The on-call engineer took a copy of
  its memory, then pressed the power button, then copied the logs and the files in
  disk/ off its disk. The last lines of auth.log are that power button.

THE CLOCKS

  Everything in the evidence is UTC: the logs, the capture, the memory image and
  disk/listing.txt. Your workspace keeps local time, and tshark and capinfos print
  local time unless told otherwise. tshark -t ud prints UTC, and so does the field
  frame.time_utc. Volatility prints UTC by itself.

THE NETWORK

  10.0.2.15     portal01
  10.0.2.2      the load balancer. Every web request reaches portal01 from this
                address. The real client's address travels in the X-Forwarded-For
                header, and that is what access.log writes in its first column
  10.0.2.3      the resolver
  10.0.2.20     fs01, the file server. Not part of this evidence
  192.0.2.150   the help desk's office

Everything here is invented for training: the company, its customers, every name and
every address. The incident was staged on a machine built for the purpose, and nothing
in the evidence can do harm.
