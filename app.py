from flask import Flask, render_template, request, jsonify, session, send_from_directory
from flask_cors import CORS
from datetime import datetime, timedelta
import heapq
import random
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import threading
import time
import json
from collections import defaultdict
import hashlib
import sqlite3
import os
from pathlib import Path

app = Flask(__name__, 
            static_folder='static',
            template_folder='templates')
app.secret_key = 'your-secret-key-here'
CORS(app)

# Ensure directories exist
Path('templates').mkdir(exist_ok=True)
Path('static').mkdir(exist_ok=True)

# Database setup
def init_db():
    conn = sqlite3.connect('healthcare.db')
    c = conn.cursor()
    
    # Create tables
    c.execute('''CREATE TABLE IF NOT EXISTS patients
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  name TEXT NOT NULL,
                  email TEXT UNIQUE,
                  phone TEXT,
                  age INTEGER,
                  emergency_contact TEXT)''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS doctors
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  name TEXT NOT NULL,
                  specialty TEXT,
                  availability TEXT,
                  max_patients_per_day INTEGER)''')
    
    c.execute('''CREATE TABLE IF NOT EXISTS appointments
                 (id INTEGER PRIMARY KEY AUTOINCREMENT,
                  patient_id INTEGER,
                  doctor_id INTEGER,
                  appointment_time DATETIME,
                  duration INTEGER,
                  status TEXT,
                  priority INTEGER,
                  is_emergency BOOLEAN,
                  symptoms TEXT,
                  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                  FOREIGN KEY (patient_id) REFERENCES patients (id),
                  FOREIGN KEY (doctor_id) REFERENCES doctors (id))''')
    
    conn.commit()
    conn.close()

# Initialize database
init_db()

# Priority queue for appointments
appointment_queue = []
appointment_counter = 0

# Slot allocation structure
doctor_slots = defaultdict(list)
waiting_times = {}

# Email configuration (use environment variables in production)
EMAIL_CONFIG = {
    'smtp_server': 'smtp.gmail.com',
    'smtp_port': 587,
    'sender_email': os.environ.get('EMAIL_USER', 'your-email@gmail.com'),
    'sender_password': os.environ.get('EMAIL_PASS', 'your-app-password')
}

class AppointmentScheduler:
    def __init__(self):
        self.doctors = self.load_doctors()
        self.slots = self.initialize_slots()
        self.lock = threading.Lock()
        
    def load_doctors(self):
        try:
            conn = sqlite3.connect('healthcare.db')
            c = conn.cursor()
            c.execute("SELECT * FROM doctors")
            doctors = c.fetchall()
            conn.close()
            return doctors
        except Exception as e:
            print(f"Error loading doctors: {e}")
            return []
    
    def initialize_slots(self):
        slots = {}
        for doctor in self.doctors:
            doctor_id = doctor[0]
            slots[doctor_id] = self.generate_time_slots(doctor[3] if len(doctor) > 3 else "9:00-17:00")
        return slots
    
    def generate_time_slots(self, availability):
        # Generate 30-minute slots from 9 AM to 5 PM
        slots = []
        try:
            # Parse availability (format: "9:00-17:00")
            times = availability.split('-')
            start_time = datetime.strptime(times[0].strip(), "%H:%M")
            end_time = datetime.strptime(times[1].strip(), "%H:%M")
            
            current = start_time
            while current < end_time:
                slots.append({
                    'time': current.strftime("%H:%M"),
                    'available': True,
                    'patient_id': None,
                    'appointment_id': None
                })
                current += timedelta(minutes=30)
        except Exception as e:
            print(f"Error generating time slots: {e}")
            # Default slots if parsing fails
            start_time = datetime.strptime("09:00", "%H:%M")
            end_time = datetime.strptime("17:00", "%H:%M")
            current = start_time
            while current < end_time:
                slots.append({
                    'time': current.strftime("%H:%M"),
                    'available': True,
                    'patient_id': None,
                    'appointment_id': None
                })
                current += timedelta(minutes=30)
        
        return slots
    
    def find_available_slot(self, doctor_id, preferred_time=None):
        with self.lock:
            if doctor_id not in self.slots:
                return None
            
            available_slots = [slot for slot in self.slots[doctor_id] 
                              if slot['available']]
            
            if preferred_time and available_slots:
                # Try to find preferred time slot
                for slot in available_slots:
                    if slot['time'] == preferred_time:
                        return slot
            
            # Return first available slot
            return available_slots[0] if available_slots else None
    
    def allocate_slot(self, appointment):
        doctor_id = appointment['doctor_id']
        preferred_time = appointment.get('preferred_time')
        
        with self.lock:
            slot = self.find_available_slot(doctor_id, preferred_time)
            
            if slot:
                slot['available'] = False
                slot['patient_id'] = appointment['patient_id']
                slot['appointment_id'] = appointment['id']
                return slot['time']
            
            return None
    
    def release_slot(self, appointment_id):
        with self.lock:
            for doctor_id, slots in self.slots.items():
                for slot in slots:
                    if slot.get('appointment_id') == appointment_id:
                        slot['available'] = True
                        slot['patient_id'] = None
                        slot['appointment_id'] = None
                        return True
            return False
    
    def calculate_wait_time(self, doctor_id, priority):
        # Calculate estimated wait time based on queue and priority
        base_wait = 15  # Base wait time in minutes
        
        # Count appointments ahead in queue
        appointments_ahead = len([a for a in appointment_queue 
                                 if a[2]['doctor_id'] == doctor_id])
        
        # Priority adjustment (lower priority number = higher priority)
        priority_multiplier = {
            1: 0.5,  # Emergency
            2: 1.0,  # High priority
            3: 1.5,  # Medium priority
            4: 2.0   # Low priority
        }
        
        wait_time = base_wait * appointments_ahead * priority_multiplier.get(priority, 1.5)
        
        return min(int(wait_time), 120)  # Cap at 2 hours

# Initialize scheduler
scheduler = AppointmentScheduler()

# Routes
@app.route('/')
def index():
    return render_template('index.html')

@app.route('/static/<path:filename>')
def serve_static(filename):
    return send_from_directory('static', filename)

@app.route('/api/doctors', methods=['GET'])
def get_doctors():
    try:
        conn = sqlite3.connect('healthcare.db')
        c = conn.cursor()
        c.execute("SELECT id, name, specialty, availability, max_patients_per_day FROM doctors")
        doctors = c.fetchall()
        conn.close()
        
        doctor_list = []
        for doctor in doctors:
            doctor_list.append({
                'id': doctor[0],
                'name': doctor[1],
                'specialty': doctor[2],
                'availability': doctor[3],
                'max_patients': doctor[4]
            })
        
        return jsonify(doctor_list)
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/appointments', methods=['POST'])
def book_appointment():
    global appointment_counter
    
    try:
        data = request.json
        
        # Validate required fields
        required_fields = ['name', 'email', 'phone', 'age', 'doctor_id', 'symptoms']
        for field in required_fields:
            if field not in data:
                return jsonify({'success': False, 'message': f'Missing field: {field}'}), 400
        
        conn = sqlite3.connect('healthcare.db')
        c = conn.cursor()
        
        # Check if patient exists
        c.execute("SELECT id FROM patients WHERE email = ?", (data['email'],))
        patient = c.fetchone()
        
        if patient:
            patient_id = patient[0]
            # Update patient information
            c.execute("""UPDATE patients 
                        SET name = ?, phone = ?, age = ?, emergency_contact = ?
                        WHERE id = ?""",
                     (data['name'], data['phone'], data['age'], 
                      data.get('emergency_contact'), patient_id))
        else:
            # Create new patient
            c.execute("""INSERT INTO patients (name, email, phone, age, emergency_contact)
                         VALUES (?, ?, ?, ?, ?)""",
                      (data['name'], data['email'], data['phone'], 
                       data['age'], data.get('emergency_contact')))
            patient_id = c.lastrowid
        
        # Calculate priority based on symptoms and emergency flag
        priority = calculate_priority(data.get('symptoms', ''), data.get('is_emergency', False))
        
        # Create appointment
        appointment_time = datetime.now()
        
        c.execute("""INSERT INTO appointments 
                     (patient_id, doctor_id, appointment_time, duration, status, priority, is_emergency, symptoms)
                     VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                  (patient_id, data['doctor_id'], appointment_time, 30, 'scheduled', 
                   priority, 1 if data.get('is_emergency', False) else 0, data.get('symptoms', '')))
        
        appointment_id = c.lastrowid
        conn.commit()
        
        # Add to priority queue
        appointment_data = {
            'id': appointment_id,
            'patient_id': patient_id,
            'doctor_id': int(data['doctor_id']),
            'priority': priority,
            'is_emergency': data.get('is_emergency', False),
            'preferred_time': data.get('preferred_time')
        }
        
        # Push to priority queue (lower priority number = higher priority)
        heapq.heappush(appointment_queue, (priority, appointment_counter, appointment_data))
        appointment_counter += 1
        
        # Allocate slot
        allocated_time = scheduler.allocate_slot(appointment_data)
        
        if allocated_time:
            # Update appointment with allocated time
            today = datetime.now().date()
            appointment_datetime = datetime.combine(
                today,
                datetime.strptime(allocated_time, "%H:%M").time()
            )
            
            c.execute("""UPDATE appointments 
                         SET appointment_time = ?, status = ?
                         WHERE id = ?""",
                      (appointment_datetime, 'confirmed', appointment_id))
            
            conn.commit()
            
            # Calculate wait time
            wait_time = scheduler.calculate_wait_time(int(data['doctor_id']), priority)
            
            # Schedule reminder in background thread
            if data.get('email'):
                threading.Thread(
                    target=schedule_reminder,
                    args=(appointment_id, data['email'], allocated_time),
                    daemon=True
                ).start()
            
            conn.close()
            
            return jsonify({
                'success': True,
                'appointment_id': appointment_id,
                'allocated_time': allocated_time,
                'estimated_wait': wait_time,
                'priority': priority
            })
        else:
            conn.close()
            return jsonify({
                'success': False,
                'message': 'No available slots for the selected doctor. Please try another time or doctor.'
            }), 400
            
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/emergency', methods=['POST'])
def handle_emergency():
    try:
        data = request.json
        
        # Validate required fields
        if not data.get('name') or not data.get('symptoms'):
            return jsonify({'success': False, 'message': 'Name and symptoms are required'}), 400
        
        # High priority emergency handling
        emergency_data = {
            'patient_name': data['name'],
            'symptoms': data['symptoms'],
            'location': data.get('location', 'Unknown'),
            'emergency_contact': data.get('emergency_contact'),
            'timestamp': datetime.now().isoformat()
        }
        
        # Trigger immediate alert
        alert_message = f"EMERGENCY: Patient {data['name']} requires immediate attention!"
        
        # Find nearest available doctor
        nearest_doctor = find_nearest_doctor(data.get('location'))
        
        # Send emergency notifications in background
        threading.Thread(
            target=send_emergency_notifications,
            args=(emergency_data, nearest_doctor),
            daemon=True
        ).start()
        
        return jsonify({
            'success': True,
            'message': 'Emergency handled successfully',
            'doctor_assigned': nearest_doctor,
            'alert': alert_message
        })
        
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/wait-time/<int:doctor_id>', methods=['GET'])
def get_wait_time(doctor_id):
    try:
        # Calculate current wait time for a doctor
        appointments_ahead = len([a for a in appointment_queue 
                                 if a[2]['doctor_id'] == doctor_id])
        
        avg_appointment_time = 30  # minutes
        wait_time = appointments_ahead * avg_appointment_time
        
        return jsonify({
            'doctor_id': doctor_id,
            'current_wait': wait_time,
            'patients_ahead': appointments_ahead,
            'estimated_completion': (datetime.now() + timedelta(minutes=wait_time)).strftime('%H:%M')
        })
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/api/appointments/<int:appointment_id>', methods=['GET'])
def get_appointment(appointment_id):
    try:
        conn = sqlite3.connect('healthcare.db')
        c = conn.cursor()
        
        c.execute("""
            SELECT a.*, p.name as patient_name, p.email, p.phone, d.name as doctor_name, d.specialty
            FROM appointments a
            JOIN patients p ON a.patient_id = p.id
            JOIN doctors d ON a.doctor_id = d.id
            WHERE a.id = ?
        """, (appointment_id,))
        
        appointment = c.fetchone()
        conn.close()
        
        if appointment:
            return jsonify({
                'success': True,
                'appointment': {
                    'id': appointment[0],
                    'patient_name': appointment[10],
                    'doctor_name': appointment[11],
                    'specialty': appointment[12],
                    'time': appointment[3],
                    'status': appointment[5],
                    'priority': appointment[6],
                    'is_emergency': appointment[7]
                }
            })
        else:
            return jsonify({'success': False, 'message': 'Appointment not found'}), 404
            
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/cancel-appointment/<int:appointment_id>', methods=['POST'])
def cancel_appointment(appointment_id):
    try:
        conn = sqlite3.connect('healthcare.db')
        c = conn.cursor()
        
        # Get appointment details
        c.execute("SELECT * FROM appointments WHERE id = ?", (appointment_id,))
        appointment = c.fetchone()
        
        if appointment:
            # Update status
            c.execute("UPDATE appointments SET status = 'cancelled' WHERE id = ?", 
                     (appointment_id,))
            
            # Remove from queue
            global appointment_queue
            appointment_queue = [a for a in appointment_queue if a[2]['id'] != appointment_id]
            heapq.heapify(appointment_queue)
            
            # Release the slot
            scheduler.release_slot(appointment_id)
            
            conn.commit()
            conn.close()
            
            return jsonify({'success': True, 'message': 'Appointment cancelled successfully'})
        
        conn.close()
        return jsonify({'success': False, 'message': 'Appointment not found'}), 404
        
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/appointments/today', methods=['GET'])
def get_today_appointments():
    try:
        conn = sqlite3.connect('healthcare.db')
        c = conn.cursor()
        
        today = datetime.now().date()
        
        c.execute("""
            SELECT a.id, a.appointment_time, a.status, a.is_emergency,
                   p.name as patient_name, d.name as doctor_name
            FROM appointments a
            JOIN patients p ON a.patient_id = p.id
            JOIN doctors d ON a.doctor_id = d.id
            WHERE DATE(a.appointment_time) = DATE(?)
            ORDER BY a.appointment_time
        """, (today.isoformat(),))
        
        appointments = c.fetchall()
        conn.close()
        
        appointment_list = []
        for apt in appointments:
            appointment_list.append({
                'id': apt[0],
                'time': datetime.strptime(apt[1], '%Y-%m-%d %H:%M:%S').strftime('%H:%M'),
                'status': apt[2],
                'is_emergency': bool(apt[3]),
                'patient': apt[4],
                'doctor': apt[5]
            })
        
        return jsonify(appointment_list)
        
    except Exception as e:
        return jsonify({'error': str(e)}), 500

# Helper functions
def calculate_priority(symptoms, is_emergency):
    if is_emergency:
        return 1
    
    # Keyword-based priority calculation
    emergency_keywords = ['chest pain', 'difficulty breathing', 'unconscious', 
                         'severe bleeding', 'stroke', 'heart attack', 'not breathing']
    high_keywords = ['high fever', 'severe pain', 'broken bone', 'head injury', 
                    'fracture', 'concussion']
    medium_keywords = ['moderate pain', 'infection', 'rash', 'cough', 'cold', 
                      'flu', 'fever']
    
    symptoms_lower = symptoms.lower()
    
    for keyword in emergency_keywords:
        if keyword in symptoms_lower:
            return 1
    
    for keyword in high_keywords:
        if keyword in symptoms_lower:
            return 2
    
    for keyword in medium_keywords:
        if keyword in symptoms_lower:
            return 3
    
    return 4  # Low priority

def find_nearest_doctor(location):
    # Simplified - in production, use geolocation and hospital data
    doctors = scheduler.load_doctors()
    if doctors:
        return random.choice(doctors)[1]
    return "On-call doctor"

def send_emergency_notifications(emergency_data, doctor):
    # Send SMS/Email to emergency contacts and hospital
    print(f"EMERGENCY ALERT: {emergency_data}")
    print(f"Assigned Doctor: {doctor}")
    
    # In production, integrate with SMS/Email APIs
    # Example using Twilio for SMS:
    """
    from twilio.rest import Client
    
    client = Client(account_sid, auth_token)
    message = client.messages.create(
        body=f"EMERGENCY: {emergency_data['patient_name']} - {emergency_data['symptoms']}",
        from_='+1234567890',
        to='+0987654321'
    )
    """

def schedule_reminder(appointment_id, email, appointment_time):
    # Wait until 1 hour before appointment
    try:
        # Parse appointment time
        apt_hour, apt_minute = map(int, appointment_time.split(':'))
        now = datetime.now()
        appointment_dt = now.replace(hour=apt_hour, minute=apt_minute, second=0, microsecond=0)
        
        # If appointment is tomorrow, adjust date
        if appointment_dt < now:
            appointment_dt = appointment_dt + timedelta(days=1)
        
        # Calculate seconds until 1 hour before appointment
        reminder_time = appointment_dt - timedelta(hours=1)
        wait_seconds = (reminder_time - now).total_seconds()
        
        if wait_seconds > 0:
            time.sleep(wait_seconds)
            send_email_reminder(email, appointment_time)
            
    except Exception as e:
        print(f"Error scheduling reminder: {e}")

def send_email_reminder(recipient_email, appointment_time):
    if not EMAIL_CONFIG['sender_email'] or EMAIL_CONFIG['sender_email'] == 'your-email@gmail.com':
        print(f"Email reminder would be sent to {recipient_email} for appointment at {appointment_time}")
        return
        
    try:
        msg = MIMEMultipart()
        msg['From'] = EMAIL_CONFIG['sender_email']
        msg['To'] = recipient_email
        msg['Subject'] = "Appointment Reminder"
        
        body = f"""
        <html>
        <body style="font-family: Arial, sans-serif; padding: 20px;">
            <h2 style="color: #2c3e50;">Healthcare Appointment Reminder</h2>
            <div style="background-color: #f8f9fa; padding: 15px; border-radius: 5px;">
                <p>This is a reminder for your upcoming appointment.</p>
                <p><strong>Appointment Time:</strong> {appointment_time}</p>
                <p><strong>Date:</strong> {datetime.now().strftime('%B %d, %Y')}</p>
                <p>Please arrive 15 minutes early.</p>
                <hr>
                <p>If you need to cancel or reschedule, please use our online portal.</p>
                <p style="color: #7f8c8d; font-size: 0.9em;">Thank you for choosing our healthcare services.</p>
            </div>
        </body>
        </html>
        """
        
        msg.attach(MIMEText(body, 'html'))
        
        server = smtplib.SMTP(EMAIL_CONFIG['smtp_server'], EMAIL_CONFIG['smtp_port'])
        server.starttls()
        server.login(EMAIL_CONFIG['sender_email'], EMAIL_CONFIG['sender_password'])
        server.send_message(msg)
        server.quit()
        
        print(f"Reminder email sent to {recipient_email}")
        
    except Exception as e:
        print(f"Failed to send email: {e}")

# Initialize sample data
def init_sample_data():
    try:
        conn = sqlite3.connect('healthcare.db')
        c = conn.cursor()
        
        # Check if doctors table is empty
        c.execute("SELECT COUNT(*) FROM doctors")
        count = c.fetchone()[0]
        
        if count == 0:
            # Add sample doctors
            sample_doctors = [
                ('Dr. Sarah Johnson', 'Cardiology', '9:00-17:00', 20),
                ('Dr. Michael Chen', 'Pediatrics', '9:00-17:00', 15),
                ('Dr. Emily Williams', 'Dermatology', '10:00-18:00', 18),
                ('Dr. James Brown', 'Orthopedics', '8:00-16:00', 16),
                ('Dr. Maria Garcia', 'Neurology', '9:00-17:00', 12)
            ]
            
            c.executemany("""INSERT INTO doctors 
                             (name, specialty, availability, max_patients_per_day)
                             VALUES (?, ?, ?, ?)""", sample_doctors)
            
            conn.commit()
            print("Sample doctors added successfully")
        
        conn.close()
    except Exception as e:
        print(f"Error initializing sample data: {e}")

init_sample_data()

if __name__ == '__main__':
    app.run(debug=True, port=5000, host='0.0.0.0')