"""Local authenticated accounts; password hashes and hashed, expiring sessions."""
import hashlib
import hmac
import re
import secrets
import time
from settle import now
ROLES={"admin","analyst","reviewer"}
ITERATIONS=600000

def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()

def password_hash(password):
    salt=secrets.token_hex(16)
    digest=hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),ITERATIONS).hex()
    return f"{ITERATIONS}${salt}${digest}"

def verify(password, stored):
    try:
        rounds,salt,digest=stored.split("$")
        computed=hashlib.pbkdf2_hmac("sha256",password.encode(),bytes.fromhex(salt),int(rounds)).hex()
        return hmac.compare_digest(computed,digest)
    except (ValueError,TypeError):
        return False

class Auth:
    def __init__(self,store):
        self.store=store
    def users(self):
        with self.store.connection() as c:
            return [dict(r) for r in c.execute("SELECT username,role,created FROM users ORDER BY username")]
    def create(self,username,password,role):
        if not isinstance(username,str) or not re.fullmatch(r"[a-zA-Z0-9_.-]{3,40}",username) or role not in ROLES:
            raise ValueError("Username: 3–40 letters, numbers, _, ., -; choose a valid role")
        if not isinstance(password,str) or not 12<=len(password)<=128:
            raise ValueError("Password must contain 12–128 characters")
        hashed=password_hash(password)
        with self.store.connection(True) as c:
            if c.execute("SELECT 1 FROM users WHERE username=?",(username,)).fetchone():
                raise ValueError("Username already exists")
            c.execute("INSERT INTO users VALUES(?,?,?,?)",(username,hashed,role,now()))
    def login(self,username,password):
        if not isinstance(username,str) or not isinstance(password,str) or len(password)>128 or len(username)>40:
            return None
        with self.store.connection() as c:
            row=c.execute("SELECT * FROM users WHERE username=?",(username,)).fetchone()
        if not row:
            # Similar work for unknown accounts.
            verify(password,f"{ITERATIONS}$"+"0"*32+"$"+"0"*64)
            return None
        if not verify(password,row["password_hash"]):
            return None
        token=secrets.token_urlsafe(32)
        with self.store.connection(True) as c:
            c.execute("DELETE FROM sessions WHERE expires<=?",(int(time.time()),))
            c.execute("INSERT INTO sessions VALUES(?,?,?)",(token_hash(token),username,int(time.time())+8*3600))
        return token
    def session(self,token):
        if not token or len(token)>128:
            return None
        with self.store.connection() as c:
            row=c.execute("SELECT u.username,u.role FROM sessions s JOIN users u ON s.username=u.username WHERE s.token_hash=? AND s.expires>?",(token_hash(token),int(time.time()))).fetchone()
            return dict(row) if row else None
    def logout(self,token):
        if token:
            with self.store.connection(True) as c:
                c.execute("DELETE FROM sessions WHERE token_hash=?",(token_hash(token),))
    def change_password(self,username,current,new):
        if not isinstance(current,str) or len(current)>128 or not isinstance(new,str) or not 12<=len(new)<=128:
            raise ValueError("New password must contain 12–128 characters")
        with self.store.connection(True) as c:
            row=c.execute("SELECT password_hash FROM users WHERE username=?",(username,)).fetchone()
            if not row or not verify(current,row[0]):
                raise ValueError("Current password incorrect")
            c.execute("UPDATE users SET password_hash=? WHERE username=?",(password_hash(new),username))
            c.execute("DELETE FROM sessions WHERE username=?",(username,))
