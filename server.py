import http.server
import socketserver
import psycopg2
import psycopg2.extras
import json
import urllib.parse
import os

# Render dynamically assigns a port, but defaults to 8000 locally
PORT = int(os.environ.get("PORT", 8000))

# Your Neon PostgreSQL Connection String
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://neondb_owner:npg_ZRI8SXwxWGd5@ep-dawn-scene-a1vipx7c-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require")

def get_db_connection():
    return psycopg2.connect(DATABASE_URL)

def init_db():
    conn = get_db_connection()
    c = conn.cursor()
    
    # Use SERIAL instead of AUTOINCREMENT for PostgreSQL
    c.execute("CREATE TABLE IF NOT EXISTS Users (id SERIAL PRIMARY KEY, username TEXT UNIQUE, password TEXT, role TEXT);")
    c.execute("CREATE TABLE IF NOT EXISTS Persons (id SERIAL PRIMARY KEY, name TEXT);")
    c.execute("CREATE TABLE IF NOT EXISTS Ratings (id SERIAL PRIMARY KEY, person_id INTEGER, rating REAL, image_data TEXT);")
    
    # Settings Table
    c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);")
    # ON CONFLICT instead of INSERT OR IGNORE
    c.execute("INSERT INTO settings (key, value) VALUES ('background_url', '') ON CONFLICT (key) DO NOTHING;")
    
    # Safely add 'name_changed' column if it doesn't exist yet
    c.execute("SELECT column_name FROM information_schema.columns WHERE table_name='users' AND column_name='name_changed';")
    if not c.fetchone():
        c.execute("ALTER TABLE Users ADD COLUMN name_changed INTEGER DEFAULT 0;")

    # Create default users (Note the %s instead of ?)
    c.execute("SELECT * FROM Users WHERE username = 'shafin'")
    if not c.fetchone():
        c.execute("INSERT INTO Users (username, password, role) VALUES ('shafin', '29743115', 'admin')")
    
    c.execute("SELECT * FROM Users WHERE username = 'rokon'")
    if not c.fetchone():
        c.execute("INSERT INTO Users (username, password, role) VALUES ('rokon', 'user123', 'user')")

    conn.commit()
    c.close()
    conn.close()

class FaceRaterAPI(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory="public", **kwargs)

    def send_json(self, data, status=200):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Access-Control-Allow-Origin', '*') 
        self.end_headers()
        self.wfile.write(json.dumps(data).encode('utf-8'))

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        
        if parsed.path == '/api/settings/background':
            conn = get_db_connection()
            c = conn.cursor()
            c.execute("SELECT value FROM settings WHERE key='background_url'")
            result = c.fetchone()
            conn.close()
            bg_url = result[0] if result else ''
            self.send_json({"url": bg_url})
            
        elif parsed.path == '/api/users':
            conn = get_db_connection()
            # RealDictCursor acts exactly like sqlite3.Row to make JSON dictionaries
            c = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            c.execute("SELECT id, username, role, name_changed FROM Users")
            users = [dict(row) for row in c.fetchall()]
            conn.close()
            self.send_json(users)
            
        elif parsed.path == '/api/data':
            conn = get_db_connection()
            c = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
            query = "SELECT r.id, p.name as subject_name, r.rating FROM Ratings r JOIN Persons p ON r.person_id = p.id"
            c.execute(query)
            data = [dict(row) for row in c.fetchall()]
            conn.close()
            self.send_json(data)
        else:
            super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get('Content-Length', 0))
        body = json.loads(self.rfile.read(length).decode('utf-8')) if length > 0 else {}

        conn = get_db_connection()
        c = conn.cursor()

        try:
            if parsed.path == '/api/settings/background':
                new_url = body.get('url', '')
                c.execute("UPDATE settings SET value=%s WHERE key='background_url'", (new_url,))
                self.send_json({"status": "success", "message": "Background updated"})
                
            elif parsed.path == '/api/login':
                c.execute("SELECT id, role FROM Users WHERE username = %s AND password = %s", (body.get('username'), body.get('password')))
                user = c.fetchone()
                if user:
                    self.send_json({"status": "success", "role": user[1]})
                else:
                    self.send_json({"error": "Invalid credentials"}, 401)

            elif parsed.path == '/api/rate':
                c.execute("SELECT id FROM Persons WHERE name = %s", (body['name'],))
                row = c.fetchone()
                if row:
                    p_id = row[0]
                else:
                    # PostgreSQL needs RETURNING id instead of lastrowid
                    c.execute("INSERT INTO Persons (name) VALUES (%s) RETURNING id", (body['name'],))
                    p_id = c.fetchone()[0]
                    
                c.execute("INSERT INTO Ratings (person_id, rating, image_data) VALUES (%s, %s, %s)", (p_id, body['rating'], body['image']))
                self.send_json({"status": "success"})

            elif parsed.path == '/api/users/add':
                c.execute("INSERT INTO Users (username, password, role) VALUES (%s, %s, %s)", (body['username'], body['password'], body['role']))
                self.send_json({"status": "success", "message": "User added"})

            elif parsed.path == '/api/users/remove':
                c.execute("DELETE FROM Users WHERE id = %s", (body['id'],))
                self.send_json({"status": "success", "message": "User deleted"})
                
            elif parsed.path == '/api/data/remove':
                c.execute("DELETE FROM Ratings WHERE id = %s", (body['id'],))
                self.send_json({"status": "success", "message": "Data deleted"})

            elif parsed.path == '/api/change_password':
                c.execute("SELECT id FROM Users WHERE username = %s AND password = %s", (body['username'], body['old_password']))
                if c.fetchone():
                    c.execute("UPDATE Users SET password = %s WHERE username = %s", (body['new_password'], body['username']))
                    self.send_json({"status": "success", "message": "Password updated successfully!"})
                else:
                    self.send_json({"error": "Incorrect old password."}, 401)
                    
            elif parsed.path == '/api/change_username':
                old_user = body['old_username']
                new_user = body['new_username']
                c.execute("SELECT name_changed FROM Users WHERE username = %s", (old_user,))
                row = c.fetchone()
                if row:
                    if row[0] == 1:
                        self.send_json({"error": "You have already changed your username once. Limit reached."}, 403)
                    else:
                        try:
                            c.execute("UPDATE Users SET username = %s, name_changed = 1 WHERE username = %s", (new_user, old_user))
                            self.send_json({"status": "success", "message": "Username successfully updated!"})
                        # Changed from sqlite3.IntegrityError to psycopg2.IntegrityError
                        except psycopg2.IntegrityError:
                            self.send_json({"error": "Username already taken. Choose another."}, 409)
                else:
                    self.send_json({"error": "User not found."}, 404)
            else:
                self.send_json({"error": "Unknown endpoint"}, 404)
                
            conn.commit()
        except Exception as e:
            conn.rollback() # Required in PostgreSQL on failure
            self.send_json({"error": str(e)}, 500)
        finally:
            c.close()
            conn.close()

if __name__ == "__main__":
    init_db()
    if not os.path.exists('public'):
        os.makedirs('public')
    with socketserver.TCPServer(("", PORT), FaceRaterAPI) as httpd:
        print(f"🚀 Face Analyzer Server Running on port {PORT}")
        httpd.serve_forever()