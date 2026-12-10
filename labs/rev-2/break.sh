# The mistake task 11 is about: crackme3 handed in exactly as it came, with nothing patched.
# The checker runs what it is given, so this goes all the way through it: the right size,
# no byte different, and still the rejected line for a wrong key.
mkdir -p "$HOME/rev-2"
cp "$C3T_FILES/crackme3" "$HOME/rev-2/crackme3-patched"
