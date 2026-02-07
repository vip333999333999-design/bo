"""
Main bot implementation for MarketplaceBot
Integrates all components and handles user interactions
"""

import logging
from datetime import datetime
from typing import Dict, List, Optional
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, ReplyKeyboardMarkup, KeyboardButton
from telegram.ext import (
    Application, 
    CommandHandler, 
    MessageHandler, 
    filters, 
    ContextTypes,
    ConversationHandler,
    CallbackQueryHandler
)

from .config import BOT_TOKEN, ADMIN_USER_ID
from .models import create_tables, User, Company, Service, Product, Job, Slot, Booking
from .database import get_db_session
from .language import get_text, get_language_flag, language_manager
from .forbidden_words_filter import forbidden_words_filter
from .company_types import company_type_manager
from .search import SearchEngine, SearchHelper
from .slot_booking import SlotManager, SlotBookingUIHelper
from .payment import PaymentProcessor, PaymentUIHelper
from .photo_handler import PhotoHandler, PhotoUIHelper
from .analytics import AnalyticsManager, AnalyticsUIHelper


# Define conversation states
(
    USER_MODE, COMPANY_MODE, 
    CHOOSE_COMPANY_TYPE, CREATE_COMPANY_STEP1, 
    CREATE_COMPANY_STEP2, CREATE_COMPANY_STEP3, 
    CREATE_COMPANY_STEP4, CREATE_COMPANY_STEP5,
    MAIN_MENU, SEARCH_TYPE, 
    SEARCH_METHOD, ENTER_CITY, 
    ENTER_NAME, SELECT_CATEGORY,
    SELECT_SUBCATEGORY, VIEW_SERVICE,
    ADD_SERVICE_STEP1, ADD_SERVICE_STEP2,
    ADD_SERVICE_STEP3, ADD_SERVICE_STEP4,
    MANAGE_SCHEDULE, ADD_SLOT_DATE,
    ADD_SLOT_START_TIME, ADD_SLOT_END_TIME,
    ADD_SLOT_DURATION, CONFIRM_SLOTS,
    SELECT_BOOKING_DATE, SELECT_BOOKING_TIME,
    CONFIRM_BOOKING, PROCESS_PAYMENT,
    VIEW_MY_BOOKINGS, CHANGE_LANGUAGE
) = range(33)


class MarketplaceBot:
    """
    Main bot class that handles all user interactions
    """
    
    def __init__(self):
        self.db_session = get_db_session()
        self.search_engine = SearchEngine(self.db_session)
        self.slot_manager = SlotManager(self.db_session)
        self.payment_processor = PaymentProcessor(self.db_session)
        self.photo_handler = PhotoHandler(self.db_session)
        self.analytics_manager = AnalyticsManager(self.db_session)
        
        # User sessions to track conversation state
        self.user_sessions: Dict[int, dict] = {}
    
    def get_user_session(self, user_id: int) -> dict:
        """
        Get or create user session
        """
        if user_id not in self.user_sessions:
            self.user_sessions[user_id] = {
                'state': MAIN_MENU,
                'language': 'ru',
                'temp_data': {}
            }
        return self.user_sessions[user_id]
    
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Start command handler
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        # Register user in database if not exists
        with self.db_session() as db:
            user = db.query(User).filter(User.telegram_id == str(user_id)).first()
            if not user:
                user = User(
                    telegram_id=str(user_id),
                    username=update.effective_user.username,
                    first_name=update.effective_user.first_name,
                    last_name=update.effective_user.last_name,
                    language_code=session['language']
                )
                db.add(user)
                db.commit()
        
        # Send welcome message
        keyboard = [
            [KeyboardButton(get_text('user_mode_option', session['language']))],
            [KeyboardButton(get_text('company_mode_option', session['language']))]
        ]
        reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
        
        await update.message.reply_text(
            get_text('main_menu_welcome', session['language']),
            reply_markup=reply_markup
        )
        
        session['state'] = USER_MODE
        return USER_MODE
    
    async def handle_user_mode(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Handle user mode selection
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        text = update.message.text
        
        if text == get_text('user_mode_option', session['language']):
            session['mode'] = 'user'
            await self.show_main_menu(update, context)
        elif text == get_text('company_mode_option', session['language']):
            session['mode'] = 'company'
            await self.handle_company_mode(update, context)
        else:
            # If it's not a mode selection, assume it's a general command
            await self.show_main_menu(update, context)
    
    async def handle_company_mode(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Handle company mode selection
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        # Show company creation options
        message = company_type_manager.get_creation_options_message(session['language'])
        
        keyboard = [
            [InlineKeyboardButton(
                f"{company_type_manager.get_type_emoji('service')} {company_type_manager.get_type_name('service', session['language'])}",
                callback_data='create_service_company'
            )],
            [InlineKeyboardButton(
                f"{company_type_manager.get_type_emoji('product')} {company_type_manager.get_type_name('product', session['language'])}",
                callback_data='create_product_company'
            )],
            [InlineKeyboardButton(
                f"{company_type_manager.get_type_emoji('job')} {company_type_manager.get_type_name('job', session['language'])}",
                callback_data='create_job_company'
            )]
        ]
        
        reply_markup = InlineKeyboardMarkup(keyboard)
        
        await update.message.reply_text(message, reply_markup=reply_markup)
    
    async def show_main_menu(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Show main menu to user
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        keyboard = [
            [KeyboardButton(get_text('search_services', session['language']))],
            [KeyboardButton(get_text('search_products', session['language']))],
            [KeyboardButton(get_text('search_jobs', session['language']))],
            [KeyboardButton(get_text('search_companies', session['language']))],
            [KeyboardButton("📊 " + get_text('statistics', session['language']))],
            [KeyboardButton("⚙️ " + get_text('language_settings', session['language']))]
        ]
        
        reply_markup = ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
        
        await update.message.reply_text(
            get_text('main_menu_welcome', session['language']),
            reply_markup=reply_markup
        )
    
    async def handle_search_selection(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Handle search type selection
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        text = update.message.text
        
        search_type = None
        if text == get_text('search_services', session['language']):
            search_type = 'service'
        elif text == get_text('search_products', session['language']):
            search_type = 'product'
        elif text == get_text('search_jobs', session['language']):
            search_type = 'job'
        elif text == get_text('search_companies', session['language']):
            search_type = 'company'
        elif text.startswith("📊"):
            await self.show_user_stats(update, context)
            return
        
        if search_type:
            session['search_type'] = search_type
            session['state'] = SEARCH_METHOD
            
            message = SearchHelper.get_search_method_menu(search_type, session['language'])
            
            keyboard = [
                [InlineKeyboardButton(
                    get_text('search_by_location', session['language']),
                    callback_data=f'search_by_location_{search_type}'
                )],
                [InlineKeyboardButton(
                    get_text('search_by_city', session['language']),
                    callback_data=f'search_by_city_{search_type}'
                )],
                [InlineKeyboardButton(
                    get_text('search_by_name', session['language']),
                    callback_data=f'search_by_name_{search_type}'
                )]
            ]
            
            reply_markup = InlineKeyboardMarkup(keyboard)
            
            await update.message.reply_text(message, reply_markup=reply_markup)
    
    async def show_user_stats(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Show user statistics
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        stats = self.analytics_manager.get_user_statistics(user_id)
        message = AnalyticsUIHelper.get_user_statistics_message(stats, session['language'])
        
        await update.message.reply_text(message)
    
    async def button_callback(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Handle inline button callbacks
        """
        query = update.callback_query
        await query.answer()
        
        user_id = query.from_user.id
        session = self.get_user_session(user_id)
        data = query.data
        
        if data.startswith('create_'):
            await self.start_company_creation(update, context, data)
        elif data.startswith('search_by_'):
            await self.handle_search_method(update, context, data)
        elif data.startswith('select_category_'):
            await self.handle_category_selection(update, context, data)
        elif data.startswith('select_service_'):
            await self.handle_service_selection(update, context, data)
        elif data.startswith('book_service_'):
            await self.handle_booking_request(update, context, data)
        elif data.startswith('confirm_booking_'):
            await self.handle_booking_confirmation(update, context, data)
    
    async def start_company_creation(self, update: Update, context: ContextTypes.DEFAULT_TYPE, data: str):
        """
        Start company creation process
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        # Extract company type from callback data
        if 'service' in data:
            company_type = 'service'
        elif 'product' in data:
            company_type = 'product'
        elif 'job' in data:
            company_type = 'job'
        else:
            company_type = 'service'  # default
        
        session['temp_data']['company_type'] = company_type
        session['state'] = CREATE_COMPANY_STEP1
        
        await update.callback_query.edit_message_text(
            f"🏢 {get_text('enter_company_name', session['language'])}:"
        )
    
    async def handle_search_method(self, update: Update, context: ContextTypes.DEFAULT_TYPE, data: str):
        """
        Handle search method selection
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        # Extract search type from callback data
        search_type = data.split('_')[-1]
        session['search_type'] = search_type
        
        if 'location' in data:
            # Handle geolocation search
            await update.callback_query.edit_message_text(
                get_text('send_location', session['language'])
            )
            # For now, redirect to city search as geolocation needs special handling
            session['state'] = ENTER_CITY
        elif 'city' in data:
            # Handle city search
            await update.callback_query.edit_message_text(
                SearchHelper.get_city_search_prompt(session['language'], search_type)
            )
            session['state'] = ENTER_CITY
        elif 'name' in data:
            # Handle name search
            await update.callback_query.edit_message_text(
                SearchHelper.get_name_search_prompt(session['language'], search_type)
            )
            session['state'] = ENTER_NAME
    
    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """
        Handle text messages based on user state
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        text = update.message.text
        
        # Handle different states
        if session['state'] == CREATE_COMPANY_STEP1:
            await self.handle_company_name(update, context, text)
        elif session['state'] == CREATE_COMPANY_STEP2:
            await self.handle_company_description(update, context, text)
        elif session['state'] == CREATE_COMPANY_STEP3:
            await self.handle_company_city(update, context, text)
        elif session['state'] == CREATE_COMPANY_STEP4:
            await self.handle_company_address(update, context, text)
        elif session['state'] == CREATE_COMPANY_STEP5:
            await self.handle_company_contact(update, context, text)
        elif session['state'] == ENTER_CITY:
            await self.handle_city_input(update, context, text)
        elif session['state'] == ENTER_NAME:
            await self.handle_name_input(update, context, text)
        else:
            # Default to main menu options
            await self.handle_search_selection(update, context)
    
    async def handle_company_name(self, update: Update, context: ContextTypes.DEFAULT_TYPE, name: str):
        """
        Handle company name input
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        # Validate company name
        is_valid, message = forbidden_words_filter.validate_company_name(name)
        if not is_valid:
            await update.message.reply_text(get_text('forbidden_word_error', session['language']))
            return
        
        session['temp_data']['name'] = name
        session['state'] = CREATE_COMPANY_STEP2
        
        await update.message.reply_text(
            f"📝 {get_text('enter_company_description', session['language'])}:"
        )
    
    async def handle_company_description(self, update: Update, context: ContextTypes.DEFAULT_TYPE, description: str):
        """
        Handle company description input
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        # Validate description
        is_valid, message = forbidden_words_filter.validate_description(description)
        if not is_valid:
            await update.message.reply_text(get_text('forbidden_word_error', session['language']))
            return
        
        session['temp_data']['description'] = description
        session['state'] = CREATE_COMPANY_STEP3
        
        await update.message.reply_text(
            f"🏙️ {get_text('enter_company_city', session['language'])}:"
        )
    
    async def handle_company_city(self, update: Update, context: ContextTypes.DEFAULT_TYPE, city: str):
        """
        Handle company city input
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        session['temp_data']['city'] = city
        session['state'] = CREATE_COMPANY_STEP4
        
        await update.message.reply_text(
            f"📍 {get_text('enter_company_address', session['language'])}:"
        )
    
    async def handle_company_address(self, update: Update, context: ContextTypes.DEFAULT_TYPE, address: str):
        """
        Handle company address input
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        session['temp_data']['address'] = address
        session['state'] = CREATE_COMPANY_STEP5
        
        await update.message.reply_text(
            f"📞 {get_text('enter_company_contact', session['language'])}:"
        )
    
    async def handle_company_contact(self, update: Update, context: ContextTypes.DEFAULT_TYPE, contact: str):
        """
        Handle company contact input and create company
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        # Create company in database
        with self.db_session() as db:
            company = Company(
                name=session['temp_data']['name'],
                description=session['temp_data']['description'],
                city=session['temp_data']['city'],
                address=session['temp_data']['address'],
                contact_info=contact,
                company_type=session['temp_data']['company_type'],
                owner_telegram_id=str(user_id),
                logo_url=None
            )
            db.add(company)
            db.commit()
            
            # Refresh to get the ID
            db.refresh(company)
        
        await update.message.reply_text(
            f"✅ {get_text('company_created_success', session['language'])}!"
        )
        
        # Reset session and return to main menu
        session['state'] = MAIN_MENU
        await self.show_main_menu(update, context)
    
    async def handle_city_input(self, update: Update, context: ContextTypes.DEFAULT_TYPE, city: str):
        """
        Handle city input for search
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        search_type = session.get('search_type', 'company')
        
        if search_type == 'service':
            results = self.search_engine.search_services_by_city(city)
            await self.display_service_results(update, context, results)
        elif search_type == 'product':
            results = self.search_engine.search_products_by_city(city)
            await self.display_product_results(update, context, results)
        elif search_type == 'job':
            results = self.search_engine.search_jobs_by_city(city)
            await self.display_job_results(update, context, results)
        elif search_type == 'company':
            results = self.search_engine.search_companies_by_city(city)
            await self.display_company_results(update, context, results)
    
    async def handle_name_input(self, update: Update, context: ContextTypes.DEFAULT_TYPE, name: str):
        """
        Handle name input for search
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        search_type = session.get('search_type', 'service')
        
        if search_type == 'service':
            results = self.search_engine.search_services_by_name(name)
            await self.display_service_results(update, context, results)
        elif search_type == 'product':
            results = self.search_engine.search_products_by_name(name)
            await self.display_product_results(update, context, results)
        elif search_type == 'job':
            results = self.search_engine.search_jobs_by_title(name)
            await self.display_job_results(update, context, results)
        elif search_type == 'company':
            results = self.search_engine.search_companies_by_name(name)
            await self.display_company_results(update, context, results)
    
    async def display_service_results(self, update: Update, context: ContextTypes.DEFAULT_TYPE, services: List[Service]):
        """
        Display service search results
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        if not services:
            await update.message.reply_text(get_text('no_results_found', session['language']))
            return
        
        for service in services[:5]:  # Show first 5 results
            message = f"💇 {service.name}\n\n"
            message += f"📝 {service.description or get_text('no_description', session['language'])}\n"
            message += f"💰 {service.price} {get_text('rubles', session['language'])}\n"
            message += f"⏱ {service.duration_minutes} {get_text('minutes', session['language'])}\n"
            message += f"🏢 {service.company.name}\n"
            message += f"📍 {service.company.city}, {service.company.address}\n"
            message += f"⭐ {service.company.rating} ({service.company.total_reviews} {get_text('reviews', session['language'])})\n\n"
            
            keyboard = [
                [InlineKeyboardButton(
                    get_text('book_now', session['language']),
                    callback_data=f'book_service_{service.id}'
                )],
                [InlineKeyboardButton(
                    get_text('add_to_favorites', session['language']),
                    callback_data=f'favorite_service_{service.id}'
                )]
            ]
            
            reply_markup = InlineKeyboardMarkup(keyboard)
            await update.message.reply_text(message, reply_markup=reply_markup)
    
    async def display_company_results(self, update: Update, context: ContextTypes.DEFAULT_TYPE, companies: List[Company]):
        """
        Display company search results
        """
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        if not companies:
            await update.message.reply_text(get_text('no_results_found', session['language']))
            return
        
        for company in companies[:5]:  # Show first 5 results
            message = f"🏢 {company.name}\n\n"
            message += f"📝 {company.description or get_text('no_description', session['language'])}\n"
            message += f"📍 {company.city}\n"
            message += f"⭐ {company.rating} ({company.total_reviews} {get_text('reviews', session['language'])})\n"
            
            # Show what's available in this company
            type_info = company_type_manager.get_type_info(company.company_type)
            message += f"{company_type_manager.get_type_emoji(company.company_type)} "
            message += f"{get_text('company_card_type', session['language'])}{company_type_manager.get_type_name(company.company_type, session['language'])}\n\n"
            
            message += f"{get_text('available_in_company', session['language'])}\n"
            if company_type_manager.can_create_content(company.company_type, 'service'):
                message += f"• {get_text('search_services', session['language'])}\n"
            if company_type_manager.can_create_content(company.company_type, 'product'):
                message += f"• {get_text('search_products', session['language'])}\n"
            if company_type_manager.can_create_content(company.company_type, 'job'):
                message += f"• {get_text('search_jobs', session['language'])}\n"
            
            keyboard = [
                [InlineKeyboardButton(
                    f"{get_text('view_services', session['language'])} (15)",
                    callback_data=f'view_company_services_{company.id}'
                )],
                [InlineKeyboardButton(
                    get_text('contact_company', session['language']),
                    callback_data=f'contact_company_{company.id}'
                )],
                [InlineKeyboardButton(
                    get_text('show_on_map', session['language']),
                    callback_data=f'map_company_{company.id}'
                )]
            ]
            
            reply_markup = InlineKeyboardMarkup(keyboard)
            await update.message.reply_text(message, reply_markup=reply_markup)
    
    async def handle_service_selection(self, update: Update, context: ContextTypes.DEFAULT_TYPE, data: str):
        """
        Handle service selection
        """
        # Extract service ID from callback data
        service_id = int(data.split('_')[-1])
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        with self.db_session() as db:
            service = db.query(Service).filter(Service.id == service_id).first()
            if service:
                message = f"💇 {service.name}\n\n"
                message += f"📝 {service.description}\n"
                message += f"💰 {service.price} {get_text('rubles', session['language'])}\n"
                message += f"⏱ {service.duration_minutes} {get_text('minutes', session['language'])}\n"
                message += f"🏢 {service.company.name}\n"
                message += f"📍 {service.company.city}, {service.company.address}\n"
                message += f"⭐ {service.company.rating}\n\n"
                
                keyboard = [
                    [InlineKeyboardButton(
                        get_text('book_now', session['language']),
                        callback_data=f'book_service_{service.id}'
                    )],
                    [InlineKeyboardButton(
                        get_text('back_button', session['language']),
                        callback_data='back_to_results'
                    )]
                ]
                
                reply_markup = InlineKeyboardMarkup(keyboard)
                await update.callback_query.edit_message_text(message, reply_markup=reply_markup)
    
    async def handle_booking_request(self, update: Update, context: ContextTypes.DEFAULT_TYPE, data: str):
        """
        Handle booking request
        """
        service_id = int(data.split('_')[-1])
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        with self.db_session() as db:
            service = db.query(Service).filter(Service.id == service_id).first()
            if service:
                # Get available dates for this service
                from datetime import datetime, timedelta
                today = datetime.now()
                available_dates = []
                
                # Get next 5 days with available slots
                for i in range(5):
                    check_date = today + timedelta(days=i)
                    slots = self.slot_manager.get_available_slots_for_date(service_id, check_date)
                    if slots:
                        available_dates.append(check_date)
                
                if not available_dates:
                    await update.callback_query.edit_message_text(
                        get_text('no_available_slots', session['language'])
                    )
                    return
                
                # Create buttons for available dates
                keyboard = []
                for date in available_dates[:5]:  # Show first 5 available dates
                    date_str = date.strftime("%d.%m.%Y")
                    day_str = date.strftime("%a")
                    keyboard.append([
                        InlineKeyboardButton(
                            f"{date_str} ({day_str})",
                            callback_data=f'select_date_{service.id}_{date.strftime("%Y-%m-%d")}'
                        )
                    ])
                
                keyboard.append([
                    InlineKeyboardButton(
                        get_text('back_button', session['language']),
                        callback_data=f'view_service_{service.id}'
                    )
                ])
                
                reply_markup = InlineKeyboardMarkup(keyboard)
                
                await update.callback_query.edit_message_text(
                    f"{get_text('select_date_for_booking', session['language'])}:",
                    reply_markup=reply_markup
                )
    
    async def handle_booking_confirmation(self, update: Update, context: ContextTypes.DEFAULT_TYPE, data: str):
        """
        Handle booking confirmation
        """
        # Extract booking details from callback data
        parts = data.split('_')
        service_id = int(parts[2])
        slot_id = int(parts[3])
        user_id = update.effective_user.id
        session = self.get_user_session(user_id)
        
        with self.db_session() as db:
            service = db.query(Service).filter(Service.id == service_id).first()
            slot = db.query(Slot).filter(Slot.id == slot_id).first()
            
            if service and slot:
                # Create booking
                import uuid
                booking_ref = f"B-{uuid.uuid4().hex[:8].upper()}"
                
                booking = self.slot_manager.book_slot(slot_id, user_id, booking_ref)
                
                if booking:
                    # Show payment screen
                    date_str = slot.date.strftime("%d %B %Y")
                    time_str = f"{slot.date.strftime('%H:%M')} - {(slot.date + timedelta(minutes=slot.duration_minutes)).strftime('%H:%M')}"
                    
                    message = PaymentUIHelper.get_payment_confirmation_message(
                        service.name,
                        service.company.name,
                        date_str,
                        time_str,
                        service.company.address,
                        service.price,
                        session['language']
                    )
                    
                    keyboard = [
                        [InlineKeyboardButton(
                            get_text('pay_stars', session['language'], count=5),
                            callback_data=f'pay_for_booking_{booking_ref}'
                        )],
                        [InlineKeyboardButton(
                            get_text('cancel_button', session['language']),
                            callback_data='cancel_booking'
                        )]
                    ]
                    
                    reply_markup = InlineKeyboardMarkup(keyboard)
                    await update.callback_query.edit_message_text(message, reply_markup=reply_markup)
    
    def run(self):
        """
        Run the bot
        """
        # Initialize database tables
        create_tables(self.db_session.bind)
        
        # Create application
        application = Application.builder().token(BOT_TOKEN).build()
        
        # Add handlers
        application.add_handler(CommandHandler("start", self.start))
        application.add_handler(CallbackQueryHandler(self.button_callback))
        application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, self.handle_message))
        
        # Run the bot
        application.run_polling()


# Translation additions for missing keys
def add_missing_translations():
    """
    Add any missing translations to the language manager
    """
    from .language import language_manager
    
    language_manager.translations.update({
        'enter_company_name': {
            'ru': 'Введите название компании',
            'en': 'Enter company name',
            'zh': '输入公司名称',
            'ja': '会社名を入力',
            'es': 'Ingrese nombre de la empresa',
            'de': 'Firmennamen eingeben',
            'ko': '회사 이름 입력',
            'ar': 'أدخل اسم الشركة'
        },
        'enter_company_description': {
            'ru': 'Введите описание компании',
            'en': 'Enter company description',
            'zh': '输入公司描述',
            'ja': '会社の説明を入力',
            'es': 'Ingrese descripción de la empresa',
            'de': 'Firmenbeschreibung eingeben',
            'ko': '회사 설명 입력',
            'ar': 'أدخل وصف الشركة'
        },
        'enter_company_city': {
            'ru': 'Введите город компании',
            'en': 'Enter company city',
            'zh': '输入公司所在城市',
            'ja': '会社の都市を入力',
            'es': 'Ingrese ciudad de la empresa',
            'de': 'Stadt des Unternehmens eingeben',
            'ko': '회사 도시 입력',
            'ar': 'أدخل مدينة الشركة'
        },
        'enter_company_address': {
            'ru': 'Введите адрес компании',
            'en': 'Enter company address',
            'zh': '输入公司地址',
            'ja': '会社の住所を入力',
            'es': 'Ingrese dirección de la empresa',
            'de': 'Adresse des Unternehmens eingeben',
            'ko': '회사 주소 입력',
            'ar': 'أدخل عنوان الشركة'
        },
        'enter_company_contact': {
            'ru': 'Введите контакт для связи',
            'en': 'Enter contact information',
            'zh': '输入联系信息',
            'ja': '連絡情報を入力',
            'es': 'Ingrese información de contacto',
            'de': 'Kontaktinformationen eingeben',
            'ko': '연락처 입력',
            'ar': 'أدخل معلومات الاتصال'
        },
        'company_created_success': {
            'ru': 'Компания успешно создана',
            'en': 'Company created successfully',
            'zh': '公司创建成功',
            'ja': '会社が正常に作成されました',
            'es': 'Empresa creada exitosamente',
            'de': 'Unternehmen erfolgreich erstellt',
            'ko': '회사가 성공적으로 생성됨',
            'ar': 'تم إنشاء الشركة بنجاح'
        },
        'send_location': {
            'ru': 'Отправьте вашу геолокацию',
            'en': 'Send your location',
            'zh': '发送您的位置',
            'ja': '位置情報を送信',
            'es': 'Envíe su ubicación',
            'de': 'Senden Sie Ihren Standort',
            'ko': '위치 정보를 보내주세요',
            'ar': 'أرسل موقعك'
        },
        'no_results_found': {
            'ru': 'Результаты не найдены',
            'en': 'No results found',
            'zh': '未找到结果',
            'ja': '結果が見つかりません',
            'es': 'No se encontraron resultados',
            'de': 'Keine Ergebnisse gefunden',
            'ko': '결과를 찾을 수 없음',
            'ar': 'لم يتم العثور على نتائج'
        },
        'no_description': {
            'ru': 'Без описания',
            'en': 'No description',
            'zh': '无描述',
            'ja': '説明なし',
            'es': 'Sin descripción',
            'de': 'Keine Beschreibung',
            'ko': '설명 없음',
            'ar': 'لا يوجد وصف'
        },
        'add_to_favorites': {
            'ru': '❤️ В избранное',
            'en': '❤️ Add to favorites',
            'zh': '❤️ 加入收藏',
            'ja': '❤️ お気に入りに追加',
            'es': '❤️ Añadir a favoritos',
            'de': '❤️ Zu Favoriten hinzufügen',
            'ko': '❤️ 즐겨찾기에 추가',
            'ar': '❤️ إضافة إلى المفضلة'
        },
        'view_services': {
            'ru': 'Смотреть услуги',
            'en': 'View services',
            'zh': '查看服务',
            'ja': 'サービスを見る',
            'es': 'Ver servicios',
            'de': 'Dienstleistungen anzeigen',
            'ko': '서비스 보기',
            'ar': 'عرض الخدمات'
        },
        'contact_company': {
            'ru': 'Контакт',
            'en': 'Contact',
            'zh': '联系',
            'ja': '連絡',
            'es': 'Contacto',
            'de': 'Kontakt',
            'ko': '연락처',
            'ar': 'جهة الاتصال'
        },
        'show_on_map': {
            'ru': 'Показать на карте',
            'en': 'Show on map',
            'zh': '在地图上显示',
            'ja': '地図に表示',
            'es': 'Mostrar en mapa',
            'de': 'Auf Karte anzeigen',
            'ko': '지도에 표시',
            'ar': 'عرض على الخريطة'
        },
        'select_date_for_booking': {
            'ru': 'Выберите дату для записи',
            'en': 'Select date for booking',
            'zh': '选择预订日期',
            'ja': '予約日を選択',
            'es': 'Seleccione fecha para reserva',
            'de': 'Datum für Buchung auswählen',
            'ko': '예약 날짜 선택',
            'ar': 'حدد تاريخ للحجز'
        },
        'no_available_slots': {
            'ru': 'Нет доступных слотов',
            'en': 'No available slots',
            'zh': '暂无可用时段',
            'ja': '利用可能なスロットがありません',
            'es': 'No hay turnos disponibles',
            'de': 'Keine Slots verfügbar',
            'ko': '사용 가능한 시간대 없음',
            'ar': 'لا توجد فتحات متاحة'
        }
    })


# Initialize missing translations
add_missing_translations()


# Entry point
def main():
    """
    Main entry point for the bot
    """
    bot = MarketplaceBot()
    bot.run()


if __name__ == '__main__':
    main()