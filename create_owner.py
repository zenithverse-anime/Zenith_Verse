"""Create (or reset the password of) the site-owner account.

Run this ONCE in a PythonAnywhere Bash console:
    cd ~/Zenith_Verse && source ~/venv/bin/activate && python create_owner.py

Public sign-up refuses the name 'zenithverse' (and look-alikes such as zen1thverse), so this script is the
only way that account can exist. The password is typed hidden and is never stored in plain text.
"""
import getpass, os, sys
from werkzeug.security import generate_password_hash
import app as A

name = A.OWNER_USERNAME
print("Owner account name: %s" % name)
pw = getpass.getpass("Choose a password (8+ characters, hidden while typing): ")
if pw != getpass.getpass("Type it again: "):
    sys.exit("The two passwords did not match. Nothing was changed.")
problem = A.password_problem(pw, name)
if problem:
    sys.exit(problem + " Nothing was changed.")

A.init_db()
with A.db() as c:
    row = c.execute("SELECT id FROM users WHERE lower(username)=lower(?)", (name,)).fetchone()
    h = generate_password_hash(pw)
    if row:
        c.execute("UPDATE users SET password_hash=?, is_verified=1 WHERE id=?", (h, row["id"]))
        print("Owner account already existed: password updated.")
    else:
        c.execute("INSERT INTO users(username,email,password_hash,is_verified) VALUES(?,?,?,1)", (name, name + "@users.invalid", h))
        print("Owner account created.")
print("Done. Log in at /login as '%s', then open /admin for traffic." % name)
