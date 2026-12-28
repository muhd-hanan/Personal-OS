from django.db import models

# Create your models here.

class Tracker(models.Model):
    CURRENCY_CHOICES = [
        ('INR', 'Rupee (₹)'),
        ('USD', 'Dollar ($)'),
        ('AED', 'Dirham (AED)'),
        ('EUR', 'Euro (€)'),
    ]
    tracker_id = models.CharField(max_length=100, unique=True, primary_key=True)
    name = models.CharField(max_length=100)
    currency = models.CharField(max_length=10, choices=CURRENCY_CHOICES, default='INR')

    def __str__(self):
        return f"{self.name} ({self.currency})"

class Entry(models.Model):
    entry_id = models.CharField(max_length=100, unique=True, primary_key=True)
    tracker = models.ForeignKey(Tracker, on_delete=models.CASCADE, related_name='entries')
    date = models.DateField()
    type = models.CharField(max_length=10, choices=[('income', 'Income'), ('expense', 'Expense')])
    description = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    remarks = models.TextField(blank=True, default='')

    def __str__(self):
        return f"{self.description} - {self.type} - {self.amount}"

class Note(models.Model):
    note_id = models.CharField(max_length=100, unique=True, primary_key=True)
    title = models.CharField(max_length=255, blank=True, default='')
    content = models.TextField(blank=True, default='')
    category = models.CharField(max_length=50, blank=True, default='')
    pinned = models.BooleanField(default=False)
    locked = models.BooleanField(default=False)
    checklist = models.TextField(blank=True, default='[]')
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()

    def __str__(self):
        return self.title or "Untitled Note"


class DiaryEntry(models.Model):
    entry_id = models.CharField(max_length=100, unique=True, primary_key=True)
    date = models.DateField(unique=True)
    title = models.CharField(max_length=255, blank=True, default='')
    content = models.TextField(blank=True, default='')
    mood = models.CharField(max_length=50, blank=True, default='')
    tags = models.TextField(blank=True, default='[]')  # JSON list of strings

    def __str__(self):
        return f"{self.date} - {self.title or 'Untitled reflection'}"


class TodoTask(models.Model):
    task_id = models.CharField(max_length=100, unique=True, primary_key=True)
    title = models.CharField(max_length=255)
    description = models.TextField(blank=True, default='')
    completed = models.BooleanField(default=False)
    due_date = models.DateField(null=True, blank=True)
    priority = models.CharField(max_length=10, choices=[('low', 'Low'), ('medium', 'Medium'), ('high', 'High')], default='medium')
    category = models.CharField(max_length=50, blank=True, default='Inbox')
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()

    def __str__(self):
        return self.title


class Reminder(models.Model):
    reminder_id = models.CharField(max_length=100, unique=True, primary_key=True)
    title = models.CharField(max_length=255)
    date = models.DateField()
    time = models.TimeField()
    repeat_next_year = models.BooleanField(default=False)
    created_at = models.BigIntegerField()
    updated_at = models.BigIntegerField()

    def __str__(self):
        return self.title


class HabitCategory(models.Model):
    category_id = models.CharField(max_length=100, unique=True, primary_key=True)
    name = models.CharField(max_length=100)
    color = models.CharField(max_length=50, default='blue')

    def __str__(self):
        return self.name


class Habit(models.Model):
    habit_id = models.CharField(max_length=100, unique=True, primary_key=True)
    title = models.CharField(max_length=255)
    category = models.CharField(max_length=100)
    created_at = models.CharField(max_length=10)  # format YYYY-MM-DD

    def __str__(self):
        return self.title


class HabitProgress(models.Model):
    habit_id = models.CharField(max_length=100)
    date = models.CharField(max_length=10)  # format YYYY-MM-DD

    class Meta:
        unique_together = ('habit_id', 'date')

    def __str__(self):
        return f"{self.habit_id} - {self.date}"


class MoneyCheckRecord(models.Model):
    record_id = models.CharField(max_length=100, unique=True, primary_key=True)
    type = models.CharField(max_length=10, choices=[('give', 'Money Given'), ('get', 'Money Received')])
    name = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    date = models.DateField()
    completed = models.BooleanField(default=False)
    created_at = models.BigIntegerField(default=0)
    updated_at = models.BigIntegerField(default=0)

    def __str__(self):
        return f"[{self.type.upper()}] {self.name} - {self.amount} ({'Settled' if self.completed else 'Pending'})"


class AppSetting(models.Model):
    key = models.CharField(max_length=100, unique=True, primary_key=True)
    value = models.TextField(blank=True, default='')

    def __str__(self):
        return self.key


class JobLocation(models.Model):
    name = models.CharField(max_length=120, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class JobOpportunity(models.Model):
    STATUS_CHOICES = [
        ('Not Applied', 'Not Applied'),
        ('Applied', 'Applied'),
        ('Called', 'Called'),
        ('Interview', 'Interview'),
        ('Rejected', 'Rejected'),
    ]

    job_id = models.CharField(max_length=100, unique=True, primary_key=True)
    title = models.CharField(max_length=255, blank=True, default='')
    company = models.CharField(max_length=255, blank=True, default='')
    experience = models.CharField(max_length=120, blank=True, default='')
    salary = models.CharField(max_length=120, blank=True, default='')
    place = models.CharField(max_length=255, blank=True, default='')
    location = models.ForeignKey(JobLocation, on_delete=models.PROTECT, related_name='jobs', null=True, blank=True)
    description = models.TextField(blank=True, default='')
    application_link = models.CharField(max_length=500, blank=True, default='')
    is_selected = models.BooleanField(default=False)
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default='Not Applied')
    created_at = models.BigIntegerField(default=0)
    updated_at = models.BigIntegerField(default=0)

    class Meta:
        ordering = ['-updated_at', '-created_at']

    def __str__(self):
        title_text = self.title or 'Untitled Job'
        company_text = f" at {self.company}" if self.company else ''
        loc_text = f" ({self.location.name})" if self.location else ''
        return f"{title_text}{company_text}{loc_text}"


class BudgetCategory(models.Model):
    CURRENCY_CHOICES = [
        ('INR', 'Rupee (₹)'),
        ('USD', 'Dollar ($)'),
        ('AED', 'Dirham (AED)'),
        ('EUR', 'Euro (€)'),
    ]
    category_id = models.CharField(max_length=100, unique=True, primary_key=True)
    name = models.CharField(max_length=120, unique=True)
    expected_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    currency = models.CharField(max_length=10, choices=CURRENCY_CHOICES, default='INR')
    created_at = models.BigIntegerField(default=0)
    updated_at = models.BigIntegerField(default=0)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return f"{self.name} (Expected: {self.currency} {self.expected_amount})"


class BudgetExpense(models.Model):
    expense_id = models.CharField(max_length=100, unique=True, primary_key=True)
    category = models.ForeignKey(BudgetCategory, on_delete=models.CASCADE, related_name='expenses')
    title = models.CharField(max_length=255)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    date = models.DateField()
    note = models.TextField(blank=True, default='')
    created_at = models.BigIntegerField(default=0)
    updated_at = models.BigIntegerField(default=0)

    class Meta:
        ordering = ['-date', '-created_at']

    def __str__(self):
        return f"{self.category.name}: {self.title} ({self.amount})"


class TimelineEntry(models.Model):
    entry_id = models.CharField(max_length=100, unique=True, primary_key=True)
    date = models.DateField(null=True, blank=True)
    title = models.CharField(max_length=255, blank=True, default='')
    content = models.TextField(blank=True, default='')
    tag = models.CharField(max_length=60, blank=True, default='')
    created_at = models.BigIntegerField(default=0)
    updated_at = models.BigIntegerField(default=0)

    class Meta:
        ordering = ['-date', '-created_at']

    def __str__(self):
        label = self.title or self.content[:40] or 'Untitled Moment'
        date_text = str(self.date) if self.date else 'Undated'
        return f"{date_text} - {label}"


