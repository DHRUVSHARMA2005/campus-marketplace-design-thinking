from flask import Flask, render_template, request, redirect, url_for, flash, jsonify
import os
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
from flask_login import login_user, login_required, logout_user, current_user
from werkzeug.utils import secure_filename
from sqlalchemy import or_, and_

from extensions import db, login_manager
from models import User, Category, Listing, ListingImage, Message, Favorite, Review, Report

app = Flask(__name__)
app.config['SECRET_KEY'] = 'your-secret-key-here'  # Change this in production
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///marketplace.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = 'static/uploads'

# Ensure upload folder exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

db.init_app(app)
login_manager.init_app(app)
login_manager.login_view = 'login'

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))

@app.route('/')
def index():
    categories = Category.query.all()
    listings = Listing.query.filter_by(status='active').order_by(Listing.created_at.desc()).all()
    return render_template('index.html', listings=listings, categories=categories)

@app.route('/create-listing', methods=['GET', 'POST'])
@login_required
def create_listing():
    if request.method == 'POST':
        title = request.form.get('title')
        description = request.form.get('description')
        price = float(request.form.get('price'))
        category_id = int(request.form.get('category_id'))
        condition = request.form.get('condition')
        
        listing = Listing(
            title=title,
            description=description,
            price=price,
            category_id=category_id,
            user_id=current_user.user_id,
            item_condition=condition
        )
        
        # Handle image upload
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename:
                filename = secure_filename(file.filename)
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)
                
                image = ListingImage(
                    listing=listing,
                    image_url=f'/static/uploads/{filename}',
                    is_primary=True
                )
                db.session.add(image)
        
        db.session.add(listing)
        db.session.commit()
        
        flash('Your listing has been created!', 'success')
        return redirect(url_for('index'))
    
    categories = Category.query.all()
    return render_template('create_listing.html', categories=categories)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        
        if user and check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for('index'))
        flash('Invalid username or password', 'danger')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        email = request.form.get('email')
        password = request.form.get('password')
        
        if User.query.filter_by(username=username).first():
            flash('Username already exists', 'danger')
            return redirect(url_for('register'))
            
        if User.query.filter_by(email=email).first():
            flash('Email already registered', 'danger')
            return redirect(url_for('register'))
            
        user = User(
            username=username,
            email=email,
            password=generate_password_hash(password),
            first_name=request.form.get('first_name'),
            last_name=request.form.get('last_name'),
            university=request.form.get('university')
        )
        
        db.session.add(user)
        db.session.commit()
        
        login_user(user)
        flash('Registration successful!', 'success')
        return redirect(url_for('index'))
    return render_template('register.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

@app.route('/my-listings')
@login_required
def my_listings():
    listings = Listing.query.filter_by(user_id=current_user.user_id).order_by(Listing.created_at.desc()).all()
    return render_template('my_listings.html', listings=listings)

@app.route('/listing/<int:listing_id>/mark-sold', methods=['POST'])
@login_required
def mark_listing_sold(listing_id):
    listing = Listing.query.get_or_404(listing_id)
    if listing.user_id != current_user.user_id:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 403
    
    listing.status = 'sold'
    db.session.commit()
    return jsonify({'success': True})

@app.route('/listing/<int:listing_id>/delete', methods=['POST'])
@login_required
def delete_listing(listing_id):
    listing = Listing.query.get_or_404(listing_id)
    if listing.user_id != current_user.user_id:
        return jsonify({'success': False, 'error': 'Unauthorized'}), 403
    
    # Delete associated images first
    for image in listing.images:
        if os.path.exists(os.path.join(app.root_path, 'static', image.image_url.lstrip('/'))):
            os.remove(os.path.join(app.root_path, 'static', image.image_url.lstrip('/')))
    
    db.session.delete(listing)
    db.session.commit()
    return jsonify({'success': True})

@app.route('/messages')
@login_required
def messages():
    # Get all messages where the user is either sender or receiver
    messages = Message.query.filter(
        or_(
            Message.sender_id == current_user.user_id,
            Message.receiver_id == current_user.user_id
        )
    ).order_by(Message.created_at.desc()).all()
    
    # Get unique users the current user has conversations with
    conversations = {}
    for message in messages:
        other_user_id = message.sender_id if message.receiver_id == current_user.user_id else message.receiver_id
        if other_user_id not in conversations:
            other_user = User.query.get(other_user_id)
            if other_user:
                conversations[other_user_id] = {
                    'user': other_user,
                    'last_message': message,
                    'unread_count': Message.query.filter_by(
                        sender_id=other_user_id,
                        receiver_id=current_user.user_id,
                        is_read=False
                    ).count()
                }
    
    return render_template('messages.html', conversations=conversations.values())

@app.route('/message/<int:user_id>')
@login_required
def get_message(user_id):
    # Get all messages between current user and the other user
    messages = Message.query.filter(
        or_(
            and_(Message.sender_id == current_user.user_id, Message.receiver_id == user_id),
            and_(Message.sender_id == user_id, Message.receiver_id == current_user.user_id)
        )
    ).order_by(Message.created_at.asc()).all()
    
    # Mark unread messages as read
    for message in messages:
        if message.receiver_id == current_user.user_id and not message.is_read:
            message.is_read = True
    
    db.session.commit()
    
    return jsonify({
        'success': True,
        'messages': [{
            'subject': message.subject,
            'content': message.content,
            'sender_id': message.sender_id,
            'sender_username': User.query.get(message.sender_id).username,
            'created_at': message.created_at.strftime('%Y-%m-%d %H:%M')
        } for message in messages]
    })

@app.route('/send-message', methods=['POST'])
@login_required
def send_message():
    receiver_username = request.form.get('receiver')
    subject = request.form.get('subject')
    content = request.form.get('content')
    
    if not all([receiver_username, subject, content]):
        flash('All fields are required', 'danger')
        return redirect(url_for('messages'))
    
    # Find receiver by username
    receiver = User.query.filter_by(username=receiver_username).first()
    if not receiver:
        flash('User not found', 'danger')
        return redirect(url_for('messages'))
    
    # Prevent sending message to self
    if receiver.user_id == current_user.user_id:
        flash('Cannot send message to yourself', 'danger')
        return redirect(url_for('messages'))
    
    # Create new message
    message = Message(
        sender_id=current_user.user_id,
        receiver_id=receiver.user_id,
        subject=subject,
        content=content
    )
    
    db.session.add(message)
    db.session.commit()
    
    flash('Message sent successfully', 'success')
    return redirect(url_for('messages'))

@app.route('/profile')
@login_required
def profile():
    # Get user's listings
    listings = Listing.query.filter_by(user_id=current_user.user_id).order_by(Listing.created_at.desc()).all()
    
    # Get user's reviews
    reviews = Review.query.filter_by(user_id=current_user.user_id).order_by(Review.created_at.desc()).all()
    
    return render_template('profile.html', user=current_user, listings=listings, reviews=reviews)

@app.route('/profile/edit', methods=['GET', 'POST'])
@login_required
def edit_profile():
    if request.method == 'POST':
        # Update user information
        current_user.first_name = request.form.get('first_name')
        current_user.last_name = request.form.get('last_name')
        current_user.university = request.form.get('university')
        current_user.bio = request.form.get('bio')
        current_user.phone = request.form.get('phone')
        
        # Handle profile image upload
        if 'profile_image' in request.files:
            file = request.files['profile_image']
            if file and file.filename:
                filename = secure_filename(file.filename)
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)
                current_user.profile_image = f'/static/uploads/{filename}'
        
        db.session.commit()
        flash('Profile updated successfully', 'success')
        return redirect(url_for('profile'))
    
    return render_template('edit_profile.html', user=current_user)

@app.route('/listing/<int:listing_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_listing(listing_id):
    listing = Listing.query.get_or_404(listing_id)
    
    # Check if user owns the listing
    if listing.user_id != current_user.user_id:
        flash('You do not have permission to edit this listing', 'danger')
        return redirect(url_for('my_listings'))
    
    if request.method == 'POST':
        # Update listing information
        listing.title = request.form.get('title')
        listing.description = request.form.get('description')
        listing.price = float(request.form.get('price'))
        listing.category_id = int(request.form.get('category_id'))
        listing.item_condition = request.form.get('condition')
        
        # Handle image upload
        if 'image' in request.files:
            file = request.files['image']
            if file and file.filename:
                # Delete old image if exists
                if listing.images:
                    old_image = listing.images[0]
                    if os.path.exists(os.path.join(app.root_path, 'static', old_image.image_url.lstrip('/'))):
                        os.remove(os.path.join(app.root_path, 'static', old_image.image_url.lstrip('/')))
                    db.session.delete(old_image)
                
                # Save new image
                filename = secure_filename(file.filename)
                filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
                file.save(filepath)
                
                image = ListingImage(
                    listing=listing,
                    image_url=f'/static/uploads/{filename}',
                    is_primary=True
                )
                db.session.add(image)
        
        db.session.commit()
        flash('Listing updated successfully', 'success')
        return redirect(url_for('my_listings'))
    
    categories = Category.query.all()
    return render_template('edit_listing.html', listing=listing, categories=categories)

@app.route('/listing/<int:listing_id>')
def view_listing(listing_id):
    listing = Listing.query.get_or_404(listing_id)
    return render_template('view_listing.html', listing=listing)

@app.route('/listing/<int:listing_id>/favorite', methods=['POST'])
@login_required
def toggle_favorite(listing_id):
    listing = Listing.query.get_or_404(listing_id)
    
    # Check if listing is already favorited
    favorite = Favorite.query.filter_by(
        user_id=current_user.user_id,
        listing_id=listing_id
    ).first()
    
    if favorite:
        # Remove from favorites
        db.session.delete(favorite)
        is_favorite = False
    else:
        # Add to favorites
        favorite = Favorite(
            user_id=current_user.user_id,
            listing_id=listing_id
        )
        db.session.add(favorite)
        is_favorite = True
    
    db.session.commit()
    return jsonify({'success': True, 'is_favorite': is_favorite})

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        
        # Create default categories if they don't exist
        if not Category.query.first():
            categories = [
                {'name': 'Textbooks', 'slug': 'textbooks', 'description': 'University textbooks and study materials'},
                {'name': 'Electronics', 'slug': 'electronics', 'description': 'Laptops, phones, and other devices'},
                {'name': 'Furniture', 'slug': 'furniture', 'description': 'Dorm and apartment furniture'},
                {'name': 'Clothing', 'slug': 'clothing', 'description': 'University apparel and clothing'},
                {'name': 'Other', 'slug': 'other', 'description': 'Miscellaneous items'}
            ]
            
            for cat in categories:
                category = Category(**cat)
                db.session.add(category)
            
            db.session.commit()
            
    app.run(debug=True) 