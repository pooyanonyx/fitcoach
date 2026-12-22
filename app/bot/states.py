from aiogram.fsm.state import State, StatesGroup


class AdminStates(StatesGroup):
    reject_reason = State()
    setting_value = State()
    ticket_reply = State()
    reduce_days = State()
    wallet_amount = State()
    wallet_reason = State()
    product_title = State()
    product_credits = State()
    product_price = State()
    product_edit_price = State()


class CoachStates(StatesGroup):
    receipt = State()
    display_name = State()
    program_title = State()   # نام برنامه (بعد از تأیید حرکات)
    program_notes = State()   # توضیحات برنامه (اختیاری)
    session_title = State()
    session_notes = State()
    ex_search = State()       # جستجوی نام حرکت
    item_notes = State()      # متن آزاد جزئیات یک حرکت (اختیاری)
    athlete_info = State()    # نام | وزن | قد | توضیح ورزشکار
    lib_search = State()      # جستجو در کتابخانه (فقط مرور)


class ExerciseAdminStates(StatesGroup):
    new_name = State()
    rename = State()
    search = State()
    url = State()     # دریافت لینک ویدئو
    media = State()   # دریافت GIF / MP4
    bank_search = State()
    bank_name = State()
    instr = State()   # متن مراحل اجرای حرکت


class UserStates(StatesGroup):
    ticket = State()   # پیام پشتیبانی
    code = State()     # کد فعال‌سازی/دعوت
    referral = State() # کد معرف
