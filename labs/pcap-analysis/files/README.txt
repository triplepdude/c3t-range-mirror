ORRINVALE LAND SURVEY - what the office gave us

Two captures from the office switch, which keeps a copy of every frame that crosses it.
Both are from Wednesday 6 January 2027.

  morning.pcap     25 minutes from 0902
  afternoon.pcap   30 minutes from 1410

Times in this note are office time. The office keeps Eastern time, as your workspace
does, so tshark -t ad prints office time too. In UTC the captures start at 1402 and 1910.

THE NETWORK    10.77.4.0/24, and one way out

  10.77.4.1      the router. Everything for the internet goes through it
  10.77.4.5      WATCH01   pings the router and the servers once a minute
  10.77.4.10     FS01      the file server. Also the office's DNS resolver and its clock
  10.77.4.20     the intranet: notices, the staff list, timesheets
                 (intranet.orrinvale.example)
  10.77.4.25     the mail server (mail.orrinvale.example)
  10.77.4.30     NAS01     holds the nightly backups. Only the backup job talks to it
  10.77.4.101    OLS-WS01  Jun Merrow
  10.77.4.102    OLS-WS02  Asha Pellin
  10.77.4.103    OLS-WS03  Dario Kessow
  10.77.4.104    OLS-WS04  Rhea Quade
  10.77.4.105    OLS-WS05  Mina Tolliver
  10.77.4.106    OLS-WS06  Petra Arlen, office manager
  10.77.4.107    OLS-WS07  Sol Brannick
  10.77.4.108    OLS-WS08  Kit Ostrow
  10.77.4.109    OLS-WS09  Nell Farrow

Anything that is not 10.77.4.x is outside the office.

WHAT THEY TOLD US

  "A bit after nine somebody was asked to sign in to the timesheets again and said the
  page looked right but felt wrong. Nobody thought more of it."

  "After lunch NAS01 logged a sign-in that was not the backup job. Nobody here says it
  was them."

  "We have not switched anything off. Tell us what happened before we do."

Everything in these files is invented for training: the office, its people, every name
and every address.
