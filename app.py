from flask import Flask, render_template, request, jsonify, session, redirect, url_for, Response
from datetime import datetime
import os
import json
import base64
import numpy as np
import cv2
import face_recognition
from flask import Flask, render_template, request, jsonify
from supabase import create_client, Client

app = Flask(__name__)
app.secret_key = "super_secret_attendance_key" # Required for secure logins

# --- ADMIN CREDENTIALS ---
ADMIN_ID = "admin"
ADMIN_PASS = "admin123"

# --- SUPABASE CONFIGURATION ---
SUPABASE_URL = "https://ixvnmgbcqilxycizzyyf.supabase.co"
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Iml4dm5tZ2JjcWlseHljaXp6eXlmIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc3MzQwMzA4MSwiZXhwIjoyMDg4OTc5MDgxfQ.9ULq4qOEP-hOIhe_85jJ7c-wVsFYiyTr2uoTdYtmhk0"
supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)

# --- HELPER FUNCTIONS ---
def get_image_from_base64(base64_string):
    """Converts base64 string from frontend into an OpenCV image"""
    encoded_data = base64_string.split(',')[1]
    nparr = np.frombuffer(base64.b64decode(encoded_data), np.uint8)
    img = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    return img

@app.route('/')
def index():
    return render_template('index.html')


@app.route('/register', methods=['POST'])
def register():
    data = request.json
    role = data.get('role', 'Student')
    name = data.get('name')
    roll_number = data.get('roll_number')
    raw_department = data.get('department')
    department = f"[{role}] {raw_department}" # NEW: Save department
    image_data = data.get('image')

    if not all([name, roll_number, department, image_data]):
        return jsonify({"error": "Missing data"}), 400

    img = get_image_from_base64(image_data)
    rgb_img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

    encodings = face_recognition.face_encodings(rgb_img)
    if len(encodings) == 0:
        return jsonify({"error": "No face detected in the image"}), 400
    
    face_encoding = encodings[0].tolist() 

    try:
        existing_student = supabase.table("students").select("*").eq("roll_number", roll_number).execute()

        if len(existing_student.data) > 0:
            # Overwrite existing student
            supabase.table("students").update({
                "name": name,
                "department": department, # NEW: Save department
                "face_encoding": json.dumps(face_encoding)
            }).eq("roll_number", roll_number).execute()
            
            return jsonify({"message": f"Updated! {name}'s profile was overwritten."}), 200
        else:
            # Insert new student
            supabase.table("students").insert({
                "name": name,
                "roll_number": roll_number,
                "department": department, # NEW: Save department
                "face_encoding": json.dumps(face_encoding)
            }).execute()
            
            return jsonify({"message": f"Success! {name} registered."}), 200

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/mark_attendance', methods=['POST'])
def mark_attendance():
    data = request.json
    image_data = data.get('image')
    mode = data.get('mode', 'Student Mode')

    if not image_data:
        return jsonify({"error": "No image provided"}), 400

    img = get_image_from_base64(image_data)
    rgb_img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

    encodings = face_recognition.face_encodings(rgb_img)
    if len(encodings) == 0:
        return jsonify({"error": "No face detected"}), 400
    
    unknown_encoding = encodings[0]
    students = supabase.table("students").select("*").execute()
    
    if not students.data:
        return jsonify({"error": "No students registered"}), 404

    for student in students.data:
        stored_encoding = np.array(json.loads(student["face_encoding"]))
        matches = face_recognition.compare_faces([stored_encoding], unknown_encoding, tolerance=0.5)
        
        if matches[0]:
            # Role validation
            student_dept = student.get("department", "")
            is_faculty_db = student_dept.startswith("[Faculty]")
            is_faculty_mode = mode == 'Faculty Mode'
            
            if is_faculty_db != is_faculty_mode:
                expected_role = "Faculty" if is_faculty_mode else "Student"
                actual_role = "Faculty" if is_faculty_db else "Student"
                return jsonify({"error": f"Identity matched as {actual_role}, but you are in {expected_role} Mode!"}), 403

            # NEW: Package up the student info to send back to the frontend
            student_info = {
                "name": student["name"],
                "roll_number": student["roll_number"],
                "department": student.get("department", "N/A")
            }

            try:
                # 1. Grab the exact local time from your computer
                now = datetime.now()
                local_date = now.strftime("%Y-%m-%d")
                local_time = now.strftime("%H:%M:%S")

                # 2. Insert the data AND the new local time into Supabase
                supabase.table("attendance").insert({
                    "student_id": student["id"],
                    "name": student["name"],
                    "date": local_date,  # This forces your local date
                    "time": local_time   # This forces your local time
                }).execute()
                
                return jsonify({"message": "Present today!", "student": student_info}), 200
            
            except Exception as e:
                if "duplicate key value" in str(e) or "Unique violation" in str(e):
                    return jsonify({"message": "Already marked present today.", "student": student_info}), 200
                return jsonify({"error": str(e)}), 500

    return jsonify({"error": "Face not recognized."}), 404
# --- SECURE ADMIN ROUTES ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user_id = request.form.get('admin_id')
        password = request.form.get('password')
        
        if user_id == ADMIN_ID and password == ADMIN_PASS:
            session['logged_in'] = True
            return redirect(url_for('dashboard'))
        else:
            return render_template('login.html', error="Invalid ID or Password")
            
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.pop('logged_in', None)
    return redirect(url_for('index'))

@app.route('/dashboard')
def dashboard():
    if not session.get('logged_in'):
        return redirect(url_for('login'))
        
    # Fetch attendance logs
    records = supabase.table("attendance").select("*").order("date", desc=True).order("time", desc=True).execute()
    
    # Fetch all registered students
    students = supabase.table("students").select("*").execute()
    
    student_list = []
    faculty_list = []
    student_ids = set()
    faculty_ids = set()
    
    for s in students.data:
        if s.get("department", "").startswith("[Faculty]"):
            faculty_list.append(s)
            faculty_ids.add(s["id"])
        else:
            student_list.append(s)
            student_ids.add(s["id"])
            
    student_records = []
    faculty_records = []
    for r in records.data:
        if r.get("student_id") in faculty_ids:
            faculty_records.append(r)
        else:
            student_records.append(r)
            
    today_date = "2026-04-23"
    
    # Pass separated to the template
    return render_template('dashboard.html', 
                           students=student_list, 
                           faculty=faculty_list,
                           student_records=student_records,
                           faculty_records=faculty_records,
                           today_date=today_date)

@app.route('/delete_student/<student_id>', methods=['POST'])
def delete_student(student_id):
    # Security check: only logged-in admins can delete
    if not session.get('logged_in'):
        return jsonify({"error": "Unauthorized"}), 403
        
    try:
        # 1. First, delete their attendance records to prevent database constraint errors
        supabase.table("attendance").delete().eq("student_id", student_id).execute()
        
        # 2. Then, delete the student's profile and face data
        supabase.table("students").delete().eq("id", student_id).execute()
        
        return jsonify({"message": "Student deleted successfully!"}), 200
    except Exception as e:
        return jsonify({"error": str(e)}), 500
# UPDATE your existing /admin route to protect it:
@app.route('/admin')
def admin():
    if not session.get('logged_in'):
        return redirect(url_for('login'))
    return render_template('admin.html')
@app.route('/export_attendance')
def export_attendance():
    if not session.get('logged_in'):
        return redirect(url_for('login'))
        
    date_filter = request.args.get('date')
    
    query = supabase.table("attendance").select("*").order("date", desc=True).order("time", desc=True)
    if date_filter:
        query = query.eq("date", date_filter)
        
    records = query.execute().data
    
    students = supabase.table("students").select("id, department").execute().data
    dept_map = {s["id"]: s.get("department", "N/A") for s in students}
    
    csv_data = "Name,Date,Time,Role & Department\n"
    for r in records:
        dept = dept_map.get(r.get("student_id"), "N/A").replace(",", " ")
        name = r.get("name", "").replace(",", " ")
        csv_data += f"{name},{r.get('date')},{r.get('time')},{dept}\n"
        
    return Response(
        csv_data,
        mimetype="text/csv",
        headers={"Content-disposition": f"attachment; filename=attendance_{date_filter if date_filter else 'all'}.csv"}
    )

if __name__ == '__main__':
    app.run(debug=True, port=5000)