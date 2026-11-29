"""
Модели базы данных.
"""
from sqlalchemy import Boolean, Column, Integer, String, DateTime, ForeignKey, Text, Index
from sqlalchemy.orm import declarative_base, relationship
from sqlalchemy.sql import func

Base = declarative_base()

class User(Base):
    __tablename__ = 'users'
    id = Column(Integer, primary_key=True)
    username = Column(String, unique=True, nullable=False)
    password_hash = Column(String, nullable=False)
    avatar = Column(String, nullable=False, default="")
    telegram_token_encrypted = Column(Text, nullable=False, default='', server_default='')
    telegram_chat_id = Column(String, nullable=False, default='', server_default='')
    reminder_minutes = Column(Integer, nullable=False, default=60, server_default='60')

class TelegramContact(Base):
    __tablename__ = 'telegram_contacts'
    bot_key = Column(String(64), primary_key=True)
    chat_id = Column(String, primary_key=True)
    username = Column(String, nullable=False, index=True, default='')


class TelegramUpdateCursor(Base):
    __tablename__ = 'telegram_update_cursors'
    bot_key = Column(String(64), primary_key=True)
    next_offset = Column(Integer, nullable=False, default=0)


class Group(Base):
    __tablename__ = 'groups'
    id = Column(Integer, primary_key=True)
    name = Column(String(100), nullable=False)
    invite_code = Column(String, unique=True, nullable=False)
    owner_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    members = relationship('GroupMember', cascade='all, delete-orphan')

class GroupMember(Base):
    __tablename__ = 'group_members'
    group_id = Column(Integer, ForeignKey('groups.id'), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    notifications_enabled = Column(Boolean, nullable=False, default=True, server_default='1')
    user = relationship('User')

class Event(Base):
    __tablename__ = 'events'
    __table_args__ = (Index('ix_events_date', 'event_date'), Index('ix_events_user_date', 'user_id', 'event_date'), Index('ix_events_group_date', 'group_id', 'event_date'))
    id = Column(Integer, primary_key=True)
    title = Column(String, nullable=False)
    description = Column(Text, nullable=True)
    event_date = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.current_timestamp())
    user_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    category = Column(String, nullable=False, default='other', server_default='other')
    group_id = Column(Integer, ForeignKey('groups.id'), nullable=True)
    series_id = Column(String, ForeignKey('event_series.id'), nullable=True, index=True)
    author = relationship('User', lazy='joined')
    group = relationship('Group', lazy='joined')
    series = relationship('EventSeries')
    revisions = relationship('EventRevision', cascade='all, delete-orphan', order_by='EventRevision.id.desc()')
    comments = relationship('Comment', cascade='all, delete-orphan', order_by='(Comment.created_at, Comment.id)')
    files = relationship("File", back_populates="event", cascade="all, delete-orphan", lazy="selectin")
    reminder_deliveries = relationship('ReminderDelivery', cascade='all, delete-orphan')
    reminder_preferences = relationship('EventReminderPreference', cascade='all, delete-orphan')

    @property
    def author_name(self):
        return self.author.username if self.author else 'Неизвестный автор'

    @property
    def group_name(self):
        return self.group.name if self.group else None


class EventSeries(Base):
    __tablename__ = 'event_series'
    id = Column(String, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    frequency = Column(String, nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.current_timestamp())


class EventRevision(Base):
    __tablename__ = 'event_revisions'
    id = Column(Integer, primary_key=True)
    event_id = Column(Integer, ForeignKey('events.id'), nullable=False, index=True)
    actor_id = Column(Integer, ForeignKey('users.id'), nullable=True)
    actor_name = Column(String, nullable=False)
    action = Column(String, nullable=False)
    changes = Column(Text, nullable=False, default='{}')
    created_at = Column(DateTime, nullable=False, server_default=func.current_timestamp())

class ReminderDelivery(Base):
    __tablename__ = 'reminder_deliveries'
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    event_id = Column(Integer, ForeignKey('events.id'), primary_key=True)
    event_time = Column(String, primary_key=True)
    chat_id = Column(String, primary_key=True)
    reminder_slot = Column(String, primary_key=True, default='primary', server_default='primary')
    status = Column(String, nullable=False)
    claimed_at = Column(Integer, nullable=False)


class EventReminderPreference(Base):
    __tablename__ = 'event_reminder_preferences'
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    event_id = Column(Integer, ForeignKey('events.id'), primary_key=True)
    mode = Column(String, nullable=False, default='profile')
    primary_minutes = Column(Integer, nullable=True)
    secondary_minutes = Column(Integer, nullable=True)


class Comment(Base):
    __tablename__ = 'comments'
    id = Column(Integer, primary_key=True)
    event_id = Column(Integer, ForeignKey('events.id'), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False)
    body = Column(Text, nullable=False)
    created_at = Column(DateTime, nullable=False, server_default=func.current_timestamp())
    author = relationship('User')
    read_receipts = relationship('CommentRead', cascade='all, delete-orphan')

    @property
    def author_name(self):
        return self.author.username if self.author else 'Неизвестный автор'


class CommentRead(Base):
    __tablename__ = 'comment_reads'
    user_id = Column(Integer, ForeignKey('users.id'), primary_key=True)
    comment_id = Column(Integer, ForeignKey('comments.id'), primary_key=True)
    read_at = Column(DateTime, nullable=False, server_default=func.current_timestamp())

class File(Base):
    __tablename__ = 'files'
    id = Column(Integer, primary_key=True)
    event_id = Column(Integer, ForeignKey('events.id'), nullable=False)
    original_name = Column(String, nullable=False)
    stored_name = Column(String, nullable=False)
    file_type = Column(String, nullable=True)
    uploaded_at = Column(DateTime, nullable=False, server_default=func.current_timestamp())
    event = relationship("Event", back_populates="files")
