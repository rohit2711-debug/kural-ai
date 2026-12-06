
import os
import sqlite3
import json
import streamlit as st
from dotenv import load_dotenv
from google import genai
from google.genai import types
from gtts import gTTS
from io import BytesIO
from datetime import date

# ---------------- CONFIGURATION ----------------

load_dotenv()
API_KEY = os.getenv("GEMINI_API_KEY")
if not API_KEY:
    try:
        API_KEY = st.secrets["GEMINI_API_KEY"]
    except Exception:
        API_KEY = None

st.set_page_config(
    page_title="Kural AI Receptionist",
    page_icon="🏥",
    layout="wide"
)

st.write("Secret keys found:", list(st.secrets.keys()))

st.title("🏥 KURAL - AI Clinic Receptionist")
st.caption("Your smart Tamil, English and Tanglish clinic assistant")

if not API_KEY:
    st.error("Gemini API key not found. Check your .env file.")
    st.stop()

client = genai.Client(api_key=API_KEY)

# ---------------- DATABASE ----------------

conn = sqlite3.connect("clinic.db", check_same_thread=False)

conn.execute("""
CREATE TABLE IF NOT EXISTS appointments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient TEXT,
    doctor TEXT,
    date TEXT,
    time TEXT
)
""")

conn.execute("""
CREATE TABLE IF NOT EXISTS handovers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    patient TEXT,
    reason TEXT,
    priority TEXT,
    conversation TEXT,
    status TEXT DEFAULT 'Pending',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
)
""")

conn.commit()

# ---------------- CLINIC INFORMATION ----------------

CLINIC_INFO = """
Clinic: Kural Care Clinic

Doctors:
Dr. Priya - General Physician
Dr. Kumar - Dentist

Opening hours: 9 AM to 8 PM
Consultation fee: Rs. 300
Location: Chennai

Available slots:
10 AM, 11 AM, 2 PM, 4 PM, 5 PM
"""

SYSTEM_PROMPT = f"""
You are Kural, a friendly clinic receptionist.

Communicate in Tamil, English and Tanglish.
Reply in the language used by the patient.

Clinic information:
{CLINIC_INFO}

Rules:
1. Answer clinic-related questions.
2. Never diagnose or prescribe medicines.
3. For emergencies, advise immediate emergency care.
4. Offer human receptionist assistance when needed.
5. Never claim a booking is completed unless saved.
6. Keep answers short and natural.
"""

# ---------------- SESSION STATE ----------------

if "messages" not in st.session_state:
    st.session_state.messages = []

if "booking" not in st.session_state:
    st.session_state.booking = None

if "handover_id" not in st.session_state:
    st.session_state.handover_id = None

if "voice_language" not in st.session_state:
    st.session_state.voice_language = "English (India)"

# ---------------- HELPER FUNCTIONS ----------------

def save_handover(reason, priority="Normal"):

    conversation = json.dumps(
        st.session_state.messages,
        ensure_ascii=False
    )

    patient = "Not provided"

    if st.session_state.booking:
        patient = st.session_state.booking.get(
            "patient", "Not provided"
        )

    cursor = conn.execute("""
        INSERT INTO handovers
        (patient, reason, priority, conversation, status)
        VALUES (?, ?, ?, ?, 'Pending')
    """, (
        patient,
        reason,
        priority,
        conversation
    ))

    conn.commit()

    st.session_state.handover_id = cursor.lastrowid


def booking_reply(prompt):

    booking = st.session_state.booking
    step = booking["step"]
    message = prompt.strip()
    lower = message.lower()

    if step == "patient":

        booking["patient"] = message
        booking["step"] = "doctor"

        return "Thank you! Which doctor would you like to consult? Dr. Priya (General Physician) or Dr. Kumar (Dentist)?"

    elif step == "doctor":

        if "kumar" in lower or "dentist" in lower:
            booking["doctor"] = "Dr. Kumar"

        elif "priya" in lower or "physician" in lower or "general" in lower:
            booking["doctor"] = "Dr. Priya"

        else:
            return "Please choose Dr. Priya or Dr. Kumar."

        booking["step"] = "date"

        return "Which date would you prefer for your appointment? You can tell me in your own words."

    elif step == "date":

        booking["date"] = message
        booking["step"] = "time"

        return "What time would you prefer? Available slots are 10 AM, 11 AM, 2 PM, 4 PM and 5 PM."

    elif step == "time":

        valid_slots = [
            "10 AM", "11 AM", "2 PM", "4 PM", "5 PM"
        ]

        selected = None

        for slot in valid_slots:
            if slot.lower() == lower:
                selected = slot
                break

        if not selected:
            return "Please choose one of these available slots: 10 AM, 11 AM, 2 PM, 4 PM or 5 PM."

        booking["time"] = selected
        booking["step"] = "confirm"

        return (
            "Please confirm your appointment:\n\n"
            f"Patient: {booking['patient']}\n\n"
            f"Doctor: {booking['doctor']}\n\n"
            f"Date: {booking['date']}\n\n"
            f"Time: {booking['time']}\n\n"
            "Would you like me to confirm this booking? Say YES or NO."
        )

    elif step == "confirm":

        if lower in ["yes", "yes please", "confirm", "okay", "ok", "ஆம்"]:

            conn.execute("""
                INSERT INTO appointments
                (patient, doctor, date, time)
                VALUES (?, ?, ?, ?)
            """, (
                booking["patient"],
                booking["doctor"],
                booking["date"],
                booking["time"]
            ))

            conn.commit()

            st.session_state.booking = None

            return (
                "Your appointment has been successfully booked! "
                "Thank you for choosing Kural Care Clinic."
            )

        elif lower in ["no", "cancel", "no thanks"]:

            st.session_state.booking = None

            return "No problem! Your booking was cancelled. Let me know if you need anything else."

        else:
            return "Please say YES to confirm or NO to cancel."

# ---------------- MAIN INTERFACE ----------------

patient_tab, receptionist_tab = st.tabs([
    "💬 Patient Assistant",
    "🖥️ Receptionist Dashboard"
])

with patient_tab:

    st.subheader("Talk to Kural")

    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.write(message["content"])

    st.subheader("🎙️ Voice Input")

    audio = st.audio_input("Record your message")

    voice_prompt = None

    if audio:
        audio_id = str(hash(audio.getvalue()))

        if st.session_state.get("last_audio_id") != audio_id:

            with st.spinner("Kural is listening..."):

                try:
                    result = client.models.generate_content(
                        model="gemini-3.5-flash-lite",
                        contents=[
                            types.Part.from_bytes(
                                data=audio.getvalue(),
                                mime_type=audio.type or "audio/wav"
                            ),
                            "Transcribe this audio. Preserve Tamil, English and Tanglish. Return only the spoken words."
                        ]
                    )

                    voice_prompt = result.text.strip()
                    st.session_state.last_audio_id = audio_id

                    st.success("You said: " + voice_prompt)

                except Exception as e:
                    st.error("Voice input error: " + str(e))

    st.session_state.voice_language = st.selectbox(
        "Choose reply speaking language",
        ["English (India)", "Tamil (India)", "Tanglish"]
    )

    prompt = st.chat_input("Type your message here...")

    if voice_prompt:
        prompt = voice_prompt

    if prompt:

        st.session_state.messages.append({
            "role": "user",
            "content": prompt
        })

        lower = prompt.lower()

        emergency_words = [
            "chest pain", "heart attack",
            "can't breathe", "cannot breathe",
            "severe bleeding", "unconscious",
            "nenju vali", "moochu vida mudiyala"
        ]

        human_words = [
            "human", "receptionist",
            "talk to a person", "real person",
            "speak to staff", "staff assistance"
        ]

        if any(word in lower for word in emergency_words):

            answer = (
                "This may be a medical emergency. "
                "Please call 112 in India or seek emergency "
                "medical care immediately. Do not wait for an "
                "appointment. I am flagging this for urgent "
                "receptionist assistance."
            )

            save_handover("Possible medical emergency", "Urgent")

        elif any(word in lower for word in human_words):

            answer = (
                "Certainly! I have notified the receptionist "
                "that you need human assistance."
            )

            save_handover("Patient requested human assistance")

        elif st.session_state.booking:

            answer = booking_reply(prompt)

        elif any(word in lower for word in [
            "book appointment",
            "book an appointment",
            "appointment booking",
            "schedule appointment",
            "appointment venum",
            "book a doctor"
        ]):

            st.session_state.booking = {
                "step": "patient"
            }

            answer = "Sure! I can help you book an appointment. May I know your full name?"

        else:

            with st.spinner("Kural is thinking..."):

                try:

                    history = "\n".join(
                        f"{m['role']}: {m['content']}"
                        for m in st.session_state.messages[-10:]
                    )

                    response = client.models.generate_content(
                        model="gemini-3.5-flash-lite",
                        contents=SYSTEM_PROMPT +
                        "\nConversation:\n" + history
                    )

                    answer = response.text

                    if not answer:
                        answer = "Sorry, I couldn't understand that. Could you repeat?"

                except Exception as e:
                    answer = "AI error: " + str(e)

        st.session_state.messages.append({
            "role": "assistant",
            "content": answer
        })

        with st.chat_message("assistant"):
            st.write(answer)

        # SPOKEN RESPONSE

        try:

            audio_buffer = BytesIO()

            language = (
                "ta" if st.session_state.voice_language == "Tamil (India)"
                else "en"
            )

            speech = gTTS(
                text=answer,
                lang=language
            )

            speech.write_to_fp(audio_buffer)

            st.audio(
                audio_buffer.getvalue(),
                format="audio/mp3"
            )

        except Exception as e:
            st.warning("Voice output unavailable: " + str(e))

        st.rerun()

with receptionist_tab:

    st.header("🖥️ Human Handover Dashboard")

    pending = conn.execute("""
        SELECT * FROM handovers
        WHERE status = 'Pending'
        ORDER BY id DESC
    """).fetchall()

    resolved = conn.execute("""
        SELECT * FROM handovers
        WHERE status = 'Resolved'
        ORDER BY id DESC
    """).fetchall()

    total_bookings = conn.execute(
        "SELECT COUNT(*) FROM appointments"
    ).fetchone()[0]

    col1, col2, col3 = st.columns(3)

    col1.metric("Total Appointments", total_bookings)
    col2.metric("Pending Assistance", len(pending))
    col3.metric("Resolved Requests", len(resolved))

    st.divider()

    st.subheader("🚨 Patients Requiring Assistance")

    if not pending:

        st.success("No pending assistance requests.")

    else:

        for row in pending:

            with st.expander(
                f"#{row[0]} | {row[1]} | {row[3]} Priority"
            ):

                st.write("**Patient:**", row[1])
                st.write("**Reason:**", row[2])
                st.write("**Priority:**", row[3])
                st.write("**Created:**", row[6])

                st.write("**Conversation:**")

                try:
                    conversation = json.loads(row[4])

                    for message in conversation:
                        st.write(
                            f"**{message['role'].title()}:** "
                            f"{message['content']}"
                        )

                except Exception:
                    st.write(row[4])

                if st.button(
                    "Mark as Resolved",
                    key=f"resolve_{row[0]}"
                ):

                    conn.execute(
                        "UPDATE handovers SET status = 'Resolved' WHERE id = ?",
                        (row[0],)
                    )

                    conn.commit()
                    st.rerun()

    st.divider()

    st.subheader("📅 Appointment Records")

    appointments = conn.execute(
        "SELECT * FROM appointments ORDER BY id DESC"
    ).fetchall()

    if appointments:

        for row in appointments:

            st.write(
                f"**Booking #{row[0]}** | "
                f"{row[1]} | {row[2]} | "
                f"{row[3]} | {row[4]}"
            )

    else:

        st.info("No appointments booked yet.")

    st.divider()

    st.subheader("✅ Resolved Requests")

    if resolved:

        for row in resolved:
            st.write(
                f"#{row[0]} - {row[1]} - {row[2]}"
            )

    else:
        st.info("No resolved requests yet.")

conn.close()
