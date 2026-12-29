from app import send_scheduled_course_notifications

if __name__ == "__main__":
    sent = send_scheduled_course_notifications()
    print(f"تم إرسال {sent} إشعاراً مجدولاً.")
