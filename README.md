# Classroom AI

**An AI-powered classroom and timetable management system for Kinnaird College for Women University, Lahore.**

Classroom AI is a conversational assistant designed to simplify classroom availability checking, faculty timetable management, leave tracking, and makeup class scheduling. It allows users to interact with the system through natural-language queries instead of manually searching through timetables and classroom records.

The application combines a locally running large language model with a Python-based backend and an SQLite database to provide an accessible and efficient classroom management solution.

## Features

### AI-Powered Assistant
- Processes natural-language requests.
- Identifies user intent and extracts relevant information.
- Understands teacher names, dates, weekdays, and time expressions.
- Supports relative date expressions such as today, tomorrow, and next Monday.

### Timetable Management
- View individual faculty timetables.
- Retrieve classroom schedules.
- Check classroom occupancy for specific dates and time slots.
- Access weekly timetable information.

### Classroom Availability
- Find available classrooms for a selected date and time.
- Check room availability against scheduled lectures.
- Account for faculty leave and makeup class bookings.

### Faculty Leave Management
- Add faculty leave for individual dates or date ranges.
- View existing leave records.
- Cancel previously recorded leave.
- Automatically account for approved leave when checking classroom availability.

### Makeup Class Scheduling
- Find available classrooms for makeup classes.
- Select the teacher, date, time, and classroom.
- Confirm or cancel booking requests.
- Prevent scheduling conflicts.
- Maintain date-specific makeup bookings without modifying the regular weekly timetable.

### User Interface
- Interactive Streamlit-based interface.
- Conversational chat experience.
- Quick actions for common operations.
- Confirmation messages for database modifications.
- Custom styling and college branding.

## Technology Stack

| Technology | Purpose |
|---|---|
| Python | Application logic and backend development |
| Streamlit | Web application interface |
| Ollama | Local language model execution |
| Llama 3.2 | Natural-language understanding |
| SQLite | Database management |
| Requests | Communication with the local Ollama service |
| HTML and CSS | Interface styling |

## Project Structure

```text
Classroom-AI/
│
├── app.py
├── ai_model.py
├── chat_engine.py
├── assistant_data.py
├── database.py
├── admin_auth.py
├── admin_database.py
├── generate_timetable.py
├── schema_migration.py
├── theme.py
├── test_database.py
├── requirements.txt
│
├── database/
├── pages/
│
├── Campus.jpeg
├── Campuss.jpeg
├── college_logo.png
├── assistant_icon.png
└── user_icon.png
```

## Installation and Setup

### Prerequisites

Ensure that the following software is installed:

- Python 3.10 or later
- Git
- Ollama

### 1. Clone the Repository

```bash
git clone https://github.com/ai-sha-codes/Classroom-AI.git
```

Navigate to the project directory:

```bash
cd Classroom-AI
```

### 2. Create a Virtual Environment

```bash
python -m venv venv
```

Activate the virtual environment.

**Windows:**
```bash
venv\Scripts\activate
```

**macOS/Linux:**
```bash
source venv/bin/activate
```

### 3. Install Dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure Ollama

Download and install Ollama from:

https://ollama.com/

Pull the required language model:

```bash
ollama pull llama3.2
```

Ensure that Ollama is running before launching the application.

### 5. Run the Application

```bash
streamlit run app.py
```

The application will be accessible at:

```text
http://localhost:8501
```

## Example Queries

Users can interact with the assistant using natural-language requests.

**Timetable Queries**
- Show Dr. Sidra Zafar's timetable for tomorrow.
- Show the weekly timetable of a teacher.
- What classes are scheduled in LC 003?

**Classroom Availability**
- Which classrooms are free tomorrow at 9 AM?
- Find an available classroom on Monday from 10 AM to 12 PM.
- Is LC 203 occupied at 2 PM?

**Faculty Leave Management**
- Dr. Sidra Zafar is on leave tomorrow.
- Add leave for a teacher from 5 November to 8 November.
- Show the current leave records.
- Cancel leave record 3.

**Makeup Class Scheduling**
- Find a free classroom for a makeup class tomorrow.
- Check available rooms for a selected time slot.
- Book an available room for a teacher.

## System Workflow

1. The user submits a request through the Streamlit interface.
2. The AI model interprets the request and identifies the intended operation.
3. Relevant information, including teacher names, dates, and time slots, is extracted.
