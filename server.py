import http.server
import socketserver
import sqlite3
import json
import urllib.parse
import os

PORT = 8000
DB_NAME = "facerater_v2.db"

def init_db():
    conn = sqlite3.connect(DB_NAME)
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS Users (id INTEGER PRIMARY KEY, username TEXT UNIQUE, password TEXT, role TEXT);")
    c.execute("CREATE TABLE IF NOT EXISTS Persons (id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT);")
    c.execute("CREATE TABLE IF NOT EXISTS Ratings (id INTEGER PRIMARY KEY AUTOINCREMENT, person_id INTEGER, rating REAL, image_data TEXT);")
    
    # New Settings Table for Background URL
    c.execute("CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);")
    c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('background_url', '')")
    
    # Safely add the 'name_changed' column to existing databases without breaking them
    try:
        c.execute("ALTER TABLE Users ADD COLUMN name_changed INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass # Column already exists

    # Create default admin and standard user if they don't exist
    c.execute("SELECT * FROM Users WHERE role = 'shafin'")
    if not c.fetchone():
        c.execute("INSERT INTO Users (username, password, role) VALUES ('shafin', '29743115', 'admin')")
    
    c.execute("SELECT * FROM Users WHERE username = 'rokon'")
    if not c.fetchone():
        c.execute("INSERT INTO Users (username, password, role) VALUES ('rokon', 'user123', 'user')")

    conn.commit()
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
        
        # New Background Fetch Endpoint
        if parsed.path == '/api/settings/background':
            conn = sqlite3.connect(DB_NAME)
            c = conn.cursor()
            c.execute("SELECT value FROM settings WHERE key='background_url'")
            result = c.fetchone()
            conn.close()
            bg_url = result[0] if result else ''
            self.send_json({"url": bg_url})
            
        elif parsed.path == '/api/users':
            conn = sqlite3.connect(DB_NAME)
            conn.row_factory = sqlite3.Row
            users = [dict(row) for row in conn.cursor().execute("SELECT id, username, role, name_changed FROM Users").fetchall()]
            conn.close()
            self.send_json(users)
            
        elif parsed.path == '/api/data':
            conn = sqlite3.connect(DB_NAME)
            conn.row_factory = sqlite3.Row
            query = "SELECT r.id, p.name as subject_name, r.rating FROM Ratings r JOIN Persons p ON r.person_id = p.id"
            data = [dict(row) for row in conn.cursor().execute(query).fetchall()]
            conn.close()
            self.send_json(data)
        else:
            super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        length = int(self.headers.get('Content-Length', 0))
        body = json.loads(self.rfile.read(length).decode('utf-8')) if length > 0 else {}

        conn = sqlite3.connect(DB_NAME)
        c = conn.cursor()

        try:
            # New Background Save Endpoint
            if parsed.path == '/api/settings/background':
                new_url = body.get('url', '')
                c.execute("UPDATE settings SET value=? WHERE key='background_url'", (new_url,))
                self.send_json({"status": "success", "message": "Background updated"})
                
            elif parsed.path == '/api/login':
                c.execute("SELECT id, role FROM Users WHERE username = ? AND password = ?", (body.get('username'), body.get('password')))
                user = c.fetchone()
                if user:
                    self.send_json({"status": "success", "role": user[1]})
                else:
                    self.send_json({"error": "Invalid credentials"}, 401)

            elif parsed.path == '/api/rate':
                c.execute("SELECT id FROM Persons WHERE name = ?", (body['name'],))
                row = c.fetchone()
                p_id = row[0] if row else c.execute("INSERT INTO Persons (name) VALUES (?)", (body['name'],)).lastrowid
                c.execute("INSERT INTO Ratings (person_id, rating, image_data) VALUES (?, ?, ?)", (p_id, body['rating'], body['image']))
                self.send_json({"status": "success"})

            elif parsed.path == '/api/users/add':
                c.execute("INSERT INTO Users (username, password, role) VALUES (?, ?, ?)", (body['username'], body['password'], body['role']))
                self.send_json({"status": "success", "message": "User added"})

            elif parsed.path == '/api/users/remove':
                c.execute("DELETE FROM Users WHERE id = ?", (body['id'],))
                self.send_json({"status": "success", "message": "User deleted"})
                
            elif parsed.path == '/api/data/remove':
                c.execute("DELETE FROM Ratings WHERE id = ?", (body['id'],))
                self.send_json({"status": "success", "message": "Data deleted"})

            elif parsed.path == '/api/change_password':
                c.execute("SELECT id FROM Users WHERE username = ? AND password = ?", (body['username'], body['old_password']))
                if c.fetchone():
                    c.execute("UPDATE Users SET password = ? WHERE username = ?", (body['new_password'], body['username']))
                    self.send_json({"status": "success", "message": "Password updated successfully!"})
                else:
                    self.send_json({"error": "Incorrect old password."}, 401)
                    
            elif parsed.path == '/api/change_username':
                old_user = body['old_username']
                new_user = body['new_username']
                c.execute("SELECT name_changed FROM Users WHERE username = ?", (old_user,))
                row = c.fetchone()
                if row:
                    if row[0] == 1:
                        self.send_json({"error": "You have already changed your username once. Limit reached."}, 403)
                    else:
                        try:
                            c.execute("UPDATE Users SET username = ?, name_changed = 1 WHERE username = ?", (new_user, old_user))
                            self.send_json({"status": "success", "message": "Username successfully updated!"})
                        except sqlite3.IntegrityError:
                            self.send_json({"error": "Username already taken. Choose another."}, 409)
                else:
                    self.send_json({"error": "User not found."}, 404)
            else:
                self.send_json({"error": "Unknown endpoint"}, 404)
                
            conn.commit()
        except Exception as e:
            self.send_json({"error": str(e)}, 500)
        finally:
            conn.close()

if __name__ == "__main__":
    init_db()
    if not os.path.exists('public'):
        os.makedirs('public')
    with socketserver.TCPServer(("", PORT), FaceRaterAPI) as httpd:
        print(f"🚀 Face Analyzer Server Running: http://localhost:{PORT}/login.html")
        httpd.serve_forever()