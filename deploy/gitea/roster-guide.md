# Roster changes

Add each cadet to roster.yml and their bare SSH public key to keys/<user>.pub in one
pull request. Usernames use firstinitial.lastname. Permanent indices 1-20 and 27-46 belong
to cadets; visitor01-visitor05 hold 21-25 and the demo account holds 26. Never recycle an
index during the academic year - that is why the cadet range continues above the visitor
and demo slots instead of absorbing them.

The five visitors start disabled without keys. The shared demonstration account is no
longer turned on from here: `sudo c3tctl demo enable` and `disable` decide it in both
directions, and keys/demo.pub is only the default for a range where nobody has ever used
the switch. The empty initial roster intentionally grants nobody access to the range.

Never put a personal private key in this repository. keys/demo-key is the one deliberate
exception - it is the private half of the shared demo account, it is meant to be readable
by everybody on the team, and the README says what that does and does not get you.

The XO approves and merges main after c3t/exercise passes. Host roster sync reads only
the merged main branch. Group membership follows the approved roster. A section plan
belongs in c3t-lessons, not in this roster repository.
