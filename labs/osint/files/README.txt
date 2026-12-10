LETTER OF AUTHORITY - C3T OSINT LAB

To the cadet holding this letter:

You are asked to find out what Tarnwick Ferries gives away to anybody who looks, using
open sources only, and to hand in what you find with c3t submit.

SCOPE
  In scope      Your own box, at the address c3t start printed, on 43/tcp, 53/udp, 53/tcp
                and 80/tcp. Every site named below lives on it and nowhere else.
  Out of scope  Everything else. The real internet has never heard of any name in this
                lab, and nothing tonight needs it.

Tarnwick Ferries does not exist. Neither do its staff, its domains, the sites that
mention it or the addresses they resolve to. They were invented so that you can do to
them what you may never do to a real person or a real organisation without a letter like
this one, signed by somebody entitled to sign it.

THE INTERNET YOU HAVE TONIGHT
Your box answers for every one of these. Ask it for a site by name:

    curl -H 'Host: trawl.example' http://BOX/

  trawl.example             Trawl, a search engine
  certwake.example          Certwake, a search of the certificate transparency log
  dnsattic.example          DNS Attic: old DNS answers, and WHOIS records by e-mail address
  pastedock.example         Pastedock, a paste site
  lensdrift.example         Lensdrift, a photo-sharing site
  quayboard.example         Quayboard, the coast's forum
  ostrelports.example       the Ostrel Coast harbour board
  www.tarnwick.example      Tarnwick Ferries, the company this is all about

Also on your box: a WHOIS server on port 43 and a DNS server on port 53.

    whois -h BOX lensdrift.example
    dig @BOX lensdrift.example NS

WHAT TO KEEP
Write down where each fact came from as you find it: the page, the record, the command.
A finding nobody can check is a rumour.

The guide is c3t lab. The tasks are c3t tasks.
