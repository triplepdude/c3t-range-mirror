#!/usr/bin/env python3
"""The portal's data: twelve hundred invented customers, the same file every time."""
import random
import sys

rng = random.Random(20270209)
first = ('Alder Birch Cedar Dale Elm Fern Grove Hazel Ives Juniper Kestrel Larch Moss Nettle Oak Pine Quill '
         'Rowan Sorrel Thorn').split()
last = ('Abbott Barlow Castell Dunmore Everly Fenwick Garrow Halden Ingram Jessop Kirkby Lorimer Marlowe '
        'Norcott Orrin Pruett Quarles Radcliffe Selwyn Thackeray').split()
rows = ['customer_id,name,email,account,balance_usd']
for number in range(1, 1201):
    a, b = rng.choice(first), rng.choice(last)
    rows.append(f'{10000 + number},{a} {b},{a.lower()}.{b.lower()}{number % 97}@customers.example,'
                f'RL-{rng.randrange(10**7, 10**8)},{rng.randrange(0, 250000) / 100:.2f}')
open(sys.argv[1], 'w').write('\n'.join(rows) + '\n')
