import json
import mimetypes
import time
import uuid
from datetime import date, datetime, time as dt_time, timedelta
from decimal import Decimal, InvalidOperation
from collections import defaultdict
from pathlib import Path

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.shortcuts import render, redirect
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST
from .models import (
    Tracker, Entry, Note, DiaryEntry, TodoTask, Reminder,
    HabitCategory, Habit, HabitProgress, MoneyCheckRecord, AppSetting,
    JobLocation, JobOpportunity, BudgetCategory, BudgetExpense, TimelineEntry,
)

DEFAULT_APP_PASSWORD = '62426'


def _is_seeded(key):
    return AppSetting.objects.filter(key=key).exists()


def _mark_seeded(key):
    AppSetting.objects.get_or_create(key=key, defaults={'value': '1'})


def _safe_int_ms(val, fallback):
    try:
        return int(val)
    except (TypeError, ValueError):
        return fallback


def verify_app_password(raw_password):
    if raw_password is None:
        return False
    setting = AppSetting.objects.filter(key='login_password').first()
    if setting and setting.value:
        return check_password(raw_password, setting.value)
    return raw_password == DEFAULT_APP_PASSWORD


def set_app_password(new_password):
    AppSetting.objects.update_or_create(
        key='login_password',
        defaults={'value': make_password(new_password)},
    )

def index(request):
    # Ensure default trackers exist if database is fresh
    all_trackers = list(Tracker.objects.prefetch_related('entries'))
    if not all_trackers:
        Tracker.objects.create(tracker_id='personal', name='Personal')
        Tracker.objects.create(tracker_id='business', name='Business')
        Tracker.objects.create(tracker_id='family', name='Family')
        all_trackers = list(Tracker.objects.prefetch_related('entries'))

    # ── EXPENSE METRICS ────────────────────────────────────────────────────────
    today = date.today()
    trackers_dict = {}
    for t in all_trackers:
        entries_list = []
        for e in t.entries.all():
            entries_list.append({
                'id': e.entry_id,
                'date': str(e.date),
                'type': e.type,
                'description': e.description,
                'amount': float(e.amount),
                'remarks': e.remarks
            })
        trackers_dict[t.tracker_id] = {
            'name': t.name,
            'currency': t.currency or 'INR',
            'entries': entries_list
        }

    # ── RECENT TODOS (single query) ───────────────────────────────────────────
    all_todos = list(TodoTask.objects.all().order_by('completed', '-created_at'))
    recent_todos = [{
        'id': t.task_id,
        'title': t.title,
        'completed': t.completed,
        'category': t.category,
    } for t in all_todos[:4]]
    total_todos = len(all_todos)
    completed_todos = sum(1 for t in all_todos if t.completed)
    todo_progress = int(round((completed_todos / total_todos) * 100)) if total_todos > 0 else 0

    # ── CONSISTENCY TRACKER (Today + 7-Day Activity, single progress query) ───
    today_str = today.strftime('%Y-%m-%d')
    habit_ids = set(Habit.objects.values_list('habit_id', flat=True))
    total_habits = len(habit_ids)
    last_7_days = [today - timedelta(days=i) for i in range(6, -1, -1)]
    last_7_strs = [d.strftime('%Y-%m-%d') for d in last_7_days]
    progress_counts = defaultdict(int)
    if habit_ids:
        for hp_date in HabitProgress.objects.filter(date__in=last_7_strs, habit_id__in=habit_ids).values_list('date', flat=True):
            progress_counts[hp_date] += 1

    today_habits_done = progress_counts.get(today_str, 0)
    consistency_percent = int(round((today_habits_done / total_habits) * 100)) if total_habits > 0 else 0

    habit_week_days = []
    week_pct_sum = 0
    for d, d_str in zip(last_7_days, last_7_strs):
        done_count = progress_counts.get(d_str, 0)
        pct = int(round((done_count / total_habits) * 100)) if total_habits > 0 else 0
        week_pct_sum += pct
        habit_week_days.append({
            'day': d.strftime('%a')[:2],
            'done': done_count,
            'pct': pct,
            'is_today': d == today,
        })
    week_consistency_avg = int(round(week_pct_sum / 7)) if total_habits > 0 else 0

    # ── MONEY CHECK (single query) ────────────────────────────────────────────
    pending_money = list(MoneyCheckRecord.objects.filter(completed=False))
    money_give_pending = sum(float(m.amount) for m in pending_money if m.type == 'give')
    money_get_pending = sum(float(m.amount) for m in pending_money if m.type == 'get')
    money_pending_count = len(pending_money)

    # ── JOB TRACKER (single query) ────────────────────────────────────────────
    job_rows = list(JobOpportunity.objects.values_list('is_selected', 'status', 'created_at'))
    total_jobs = len(job_rows)
    selected_statuses = [status for is_sel, status, _ in job_rows if is_sel]
    selected_jobs_count = len(selected_statuses)
    applied_jobs_count = sum(1 for st in selected_statuses if st == 'Applied')
    called_jobs_count = sum(1 for st in selected_statuses if st == 'Called')
    interview_jobs_count = sum(1 for st in selected_statuses if st == 'Interview')
    today_jobs_count = 0
    for _, _, ts in job_rows:
        if ts:
            sec = ts / 1000.0 if ts >= 1e12 else ts
            try:
                if datetime.fromtimestamp(sec).date() == today:
                    today_jobs_count += 1
            except (OSError, OverflowError, ValueError):
                pass
    selected_pct = int(round((selected_jobs_count / total_jobs) * 100)) if total_jobs > 0 else 0
    applied_pct = int(round((applied_jobs_count / selected_jobs_count) * 100)) if selected_jobs_count > 0 else 0
    called_pct = int(round((called_jobs_count / selected_jobs_count) * 100)) if selected_jobs_count > 0 else 0
    interview_pct = int(round((interview_jobs_count / selected_jobs_count) * 100)) if selected_jobs_count > 0 else 0
    today_jobs_pct = int(round((today_jobs_count / total_jobs) * 100)) if total_jobs > 0 else 0

    job_pipeline_cards = [
        {
            'key': 'all',
            'label': 'All Jobs',
            'sub': 'Total Pool',
            'icon': 'fa-briefcase',
            'count': total_jobs,
            'pct': 100 if total_jobs > 0 else 0,
            'color': '#a78bfa',
            'glow': 'rgba(167, 139, 250, 0.24)',
            'badge_cls': 'bg-violet-500/15 text-violet-300 border-violet-400/25',
            'icon_cls': 'bg-violet-500/15 text-violet-300 border-violet-400/30',
            'path': 'M0,34 C18,32 28,22 46,24 C64,26 76,12 96,16 C110,19 124,8 140,6',
            'end_x': 140,
            'end_y': 6,
        },
        {
            'key': 'selected',
            'label': 'Selected',
            'sub': 'Choosed by me',
            'icon': 'fa-circle-check',
            'count': selected_jobs_count,
            'pct': selected_pct,
            'color': '#2dd4bf',
            'glow': 'rgba(45, 212, 191, 0.24)',
            'badge_cls': 'bg-teal-500/15 text-teal-300 border-teal-400/25',
            'icon_cls': 'bg-teal-500/15 text-teal-300 border-teal-400/30',
            'path': 'M0,36 C20,30 34,34 52,22 C70,10 86,20 106,12 C120,7 130,10 140,8',
            'end_x': 140,
            'end_y': 8,
        },
        {
            'key': 'applied',
            'label': 'Applied',
            'sub': 'Submitted',
            'icon': 'fa-paper-plane',
            'count': applied_jobs_count,
            'pct': applied_pct,
            'color': '#38bdf8',
            'glow': 'rgba(56, 189, 248, 0.24)',
            'badge_cls': 'bg-sky-500/15 text-sky-300 border-sky-400/25',
            'icon_cls': 'bg-sky-500/15 text-sky-300 border-sky-400/30',
            'path': 'M0,26 C22,30 36,16 56,22 C76,28 94,14 112,18 C126,21 132,12 140,10',
            'end_x': 140,
            'end_y': 10,
        },
        {
            'key': 'called',
            'label': 'Called',
            'sub': 'Recruiter Call',
            'icon': 'fa-phone-volume',
            'count': called_jobs_count,
            'pct': called_pct,
            'color': '#fb7185',
            'glow': 'rgba(251, 113, 133, 0.24)',
            'badge_cls': 'bg-rose-500/15 text-rose-300 border-rose-400/25',
            'icon_cls': 'bg-rose-500/15 text-rose-300 border-rose-400/30',
            'path': 'M0,20 C20,14 34,26 54,18 C74,10 88,28 110,22 C124,18 132,15 140,12',
            'end_x': 140,
            'end_y': 12,
        },
        {
            'key': 'interview',
            'label': 'Interview',
            'sub': 'Active Round',
            'icon': 'fa-comments',
            'count': interview_jobs_count,
            'pct': interview_pct,
            'color': '#34d399',
            'glow': 'rgba(52, 211, 153, 0.24)',
            'badge_cls': 'bg-emerald-500/15 text-emerald-300 border-emerald-400/25',
            'icon_cls': 'bg-emerald-500/15 text-emerald-300 border-emerald-400/30',
            'path': 'M0,38 C18,34 32,26 50,28 C68,30 82,16 102,14 C118,12 128,8 140,5',
            'end_x': 140,
            'end_y': 5,
        },
        {
            'key': 'today_job',
            'label': 'Today Job',
            'sub': 'New Listings',
            'icon': 'fa-calendar-day',
            'count': today_jobs_count,
            'pct': today_jobs_pct,
            'color': '#818cf8',
            'glow': 'rgba(129, 140, 248, 0.24)',
            'badge_cls': 'bg-indigo-500/15 text-indigo-300 border-indigo-400/25',
            'icon_cls': 'bg-indigo-500/15 text-indigo-300 border-indigo-400/30',
            'path': 'M0,36 C24,34 40,28 60,26 C80,24 98,16 118,12 C128,10 134,8 140,6',
            'end_x': 140,
            'end_y': 6,
        },
    ]

    # ── UPCOMING REMINDERS (single query) ───────────────────────────────────
    now_dt = datetime.now()
    reminders_list = []
    today_reminders_count = 0
    for r in Reminder.objects.all():
        if r.date == today or (r.repeat_next_year and r.date.month == today.month and r.date.day == today.day):
            today_reminders_count += 1
        target_dt = datetime.combine(r.date, r.time)
        has_passed = target_dt < now_dt
        is_recurring = False
        if has_passed and r.repeat_next_year:
            is_recurring = True
            while target_dt < now_dt:
                try:
                    target_dt = target_dt.replace(year=target_dt.year + 1)
                except ValueError:
                    target_dt = target_dt.replace(year=target_dt.year + 1, day=28)

        reminders_list.append({
            'title': r.title,
            'date': target_dt.date().strftime('%Y-%m-%d'),
            'time': r.time.strftime('%H:%M'),
            'target_dt': target_dt,
            'is_recurring': is_recurring
        })

    reminders_count = len(reminders_list)
    reminders_list.sort(key=lambda x: x['target_dt'])
    index_reminders_list = [{
        'title': r['title'],
        'date': r['date'],
        'time': r['time'],
        'is_recurring': r['is_recurring']
    } for r in reminders_list[:3]]

    # ── BUDGET TRACKING (Expected vs. Spent) ──────────────────────────────────
    budget_spent_map = defaultdict(float)
    budget_all_expenses = list(BudgetExpense.objects.all())
    for exp in budget_all_expenses:
        budget_spent_map[exp.category_id] += float(exp.amount)

    budget_items = []
    budget_total_expected = 0.0
    budget_total_spent = 0.0
    for cat in BudgetCategory.objects.all():
        expected = float(cat.expected_amount)
        spent = budget_spent_map.get(cat.category_id, 0.0)
        rate = round((spent / expected) * 100, 1) if expected > 0 else (100.0 if spent > 0 else 0.0)
        budget_total_expected += expected
        budget_total_spent += spent
        budget_items.append({
            'id': cat.category_id,
            'name': cat.name,
            'expected': expected,
            'spent': spent,
            'remaining': expected - spent,
            'rate': rate,
        })

    budget_total_remaining = budget_total_expected - budget_total_spent
    budget_overall_rate = (
        round((budget_total_spent / budget_total_expected) * 100, 1)
        if budget_total_expected > 0
        else (100.0 if budget_total_spent > 0 else 0.0)
    )
    budget_overall_bar_pct = min(100, max(0, budget_overall_rate))
    budget_expenses_count = len(budget_all_expenses)

    context = {
        # Trackers and full filtering context
        'trackers_json':        json.dumps(trackers_dict),
        'today_year':           today.year,
        'today_month':          today.month,
        # Todos
        'recent_todos':         recent_todos,
        'total_todos':          total_todos,
        'completed_todos':      completed_todos,
        'todo_progress':        todo_progress,
        # Consistency
        'total_habits':         total_habits,
        'today_habits_done':    today_habits_done,
        'consistency_percent':  consistency_percent,
        'habit_week_days':      habit_week_days,
        'week_consistency_avg': week_consistency_avg,
        # Money Check
        'money_give_pending':   money_give_pending,
        'money_get_pending':    money_get_pending,
        'money_pending_count':  money_pending_count,
        # Job Tracker
        'total_jobs':           total_jobs,
        'selected_jobs_count':  selected_jobs_count,
        'job_pipeline_cards':   job_pipeline_cards,
        # Reminders
        'reminders_count':       reminders_count,
        'today_reminders_count': today_reminders_count,
        'index_reminders_json':  json.dumps(index_reminders_list),
        # Budget Tracking
        'budget_items_json':       json.dumps(budget_items),
        'budget_categories_count': len(budget_items),
        'budget_expenses_count':   budget_expenses_count,
        'budget_total_expected':   budget_total_expected,
        'budget_total_spent':      budget_total_spent,
        'budget_total_remaining':  budget_total_remaining,
        'budget_overall_rate':     budget_overall_rate,
        'budget_overall_bar_pct':  budget_overall_bar_pct,
    }
    return render(request, 'index.html', context)

@ensure_csrf_cookie
def expense(request):
    # Ensure default trackers exist if database is fresh
    if not Tracker.objects.exists():
        Tracker.objects.create(tracker_id='personal', name='Personal')
        Tracker.objects.create(tracker_id='business', name='Business')
        Tracker.objects.create(tracker_id='family', name='Family')
    
    # Package all trackers and their entries for the template (optimized with prefetch_related)
    trackers_dict = {}
    for t in Tracker.objects.prefetch_related('entries'):
        entries_list = []
        for e in t.entries.all():
            entries_list.append({
                'id': e.entry_id,
                'date': str(e.date),
                'type': e.type,
                'description': e.description,
                'amount': float(e.amount),
                'remarks': e.remarks
            })
        trackers_dict[t.tracker_id] = {
            'name': t.name,
            'currency': t.currency or 'INR',
            'entries': entries_list
        }
    
    context = {
        'trackers_json': json.dumps(trackers_dict)
    }
    return render(request, 'expense.html', context)


@ensure_csrf_cookie
def money_check(request):
    money_records = []
    for r in MoneyCheckRecord.objects.all().order_by('-date', '-created_at'):
        money_records.append({
            'id': r.record_id,
            'type': r.type,
            'name': r.name,
            'amount': float(r.amount),
            'date': str(r.date),
            'completed': r.completed,
            'createdAt': r.created_at,
            'updatedAt': r.updated_at
        })
    context = {
        'money_records_json': json.dumps(money_records)
    }
    return render(request, 'money_check.html', context)



@require_POST
def save_money_records(request):
    try:
        data = json.loads(request.body)
        if not isinstance(data, list):
            data = data.get('records', [])

        incoming_ids = [str(item['id']) for item in data]
        with transaction.atomic():
            MoneyCheckRecord.objects.exclude(record_id__in=incoming_ids).delete()

            for item in data:
                date_val = date.today()
                if item.get('date'):
                    try:
                        date_val = datetime.strptime(str(item['date']), "%Y-%m-%d").date()
                    except Exception:
                        date_val = date.today()

                try:
                    amount_val = Decimal(str(item.get('amount', 0)))
                except Exception:
                    amount_val = Decimal('0')

                now_ms = int(time.time() * 1000)
                MoneyCheckRecord.objects.update_or_create(
                    record_id=str(item['id']),
                    defaults={
                        'type': item.get('type', 'give'),
                        'name': str(item.get('name', '')).strip(),
                        'amount': amount_val,
                        'date': date_val,
                        'completed': bool(item.get('completed', False)),
                        'created_at': _safe_int_ms(item.get('createdAt'), now_ms),
                        'updated_at': _safe_int_ms(item.get('updatedAt'), now_ms),
                    }
                )
        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)




@require_POST
def save_data(request):
    try:
        data = json.loads(request.body)
        incoming_tracker_ids = list(data.keys())

        with transaction.atomic():
            # 1. Delete trackers that are no longer in incoming data
            Tracker.objects.exclude(tracker_id__in=incoming_tracker_ids).delete()

            for t_id, t_data in data.items():
                currency = (t_data.get('currency') or 'INR').strip().upper()
                if currency not in {'INR', 'USD', 'AED', 'EUR'}:
                    currency = 'INR'
                # 2. Get or create tracker
                tracker, created = Tracker.objects.get_or_create(
                    tracker_id=t_id,
                    defaults={'name': t_data['name'], 'currency': currency}
                )
                updates = []
                if not created and tracker.name != t_data['name']:
                    tracker.name = t_data['name']
                    updates.append('name')
                if not created and t_data.get('currency') and tracker.currency != currency:
                    tracker.currency = currency
                    updates.append('currency')
                if updates:
                    tracker.save(update_fields=updates)

                # 3. Synchronize entries
                incoming_entries = t_data.get('entries', [])
                incoming_entry_ids = [e['id'] for e in incoming_entries]

                # Delete entries not in incoming data for this tracker
                tracker.entries.exclude(entry_id__in=incoming_entry_ids).delete()

                for e_data in incoming_entries:
                    Entry.objects.update_or_create(
                        entry_id=e_data['id'],
                        defaults={
                            'tracker': tracker,
                            'date': e_data['date'],
                            'type': e_data['type'],
                            'description': e_data['description'],
                            'amount': e_data['amount'],
                            'remarks': e_data.get('remarks', '')
                        }
                    )
        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)




@require_POST
def create_tracker(request):
    try:
        data = json.loads(request.body)
        name = data.get('name', '').strip()
        if not name:
            return JsonResponse({'status': 'error', 'message': 'Tracker name is required'}, status=400)

        currency = (data.get('currency') or 'INR').strip().upper()
        if currency not in {'INR', 'USD', 'AED', 'EUR'}:
            currency = 'INR'

        # Generate collision-safe ID matching tracker_<timestamp>_<rand>
        tracker_id = f"tracker_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"

        tracker = Tracker.objects.create(
            tracker_id=tracker_id,
            name=name,
            currency=currency
        )
        return JsonResponse({'status': 'success', 'tracker_id': tracker.tracker_id, 'currency': tracker.currency})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)

@require_POST
def delete_tracker(request):
    try:
        data = json.loads(request.body)
        tracker_id = data.get('tracker_id')
        if not tracker_id:
            return JsonResponse({'status': 'error', 'message': 'Tracker ID is required'}, status=400)
        
        deleted_count, _ = Tracker.objects.filter(tracker_id=tracker_id).delete()
        if deleted_count == 0:
            return JsonResponse({'status': 'error', 'message': 'Tracker not found'}, status=404)
        return JsonResponse({'status': 'success', 'deleted_count': deleted_count})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)



@require_POST
def save_entry(request):
    try:
        data = json.loads(request.body)
        entry_id = data.get('id')
        tracker_id = data.get('tracker_id')
        date = data.get('date')
        entry_type = data.get('type')
        description = data.get('description', '').strip()
        amount = data.get('amount')
        remarks = data.get('remarks', '').strip()
        budget_category_id = (data.get('budget_category_id') or '').strip()

        if not all([tracker_id, date, entry_type, description, amount]):
            return JsonResponse({'status': 'error', 'message': 'Missing required fields'}, status=400)

        tracker = Tracker.objects.get(tracker_id=tracker_id)

        try:
            amount_dec = Decimal(str(amount))
        except (InvalidOperation, ValueError, TypeError):
            return JsonResponse({'status': 'error', 'message': 'Amount must be a valid number'}, status=400)

        if amount_dec <= 0:
            return JsonResponse({'status': 'error', 'message': 'Amount must be greater than zero'}, status=400)

        # If entry_id is not provided, generate a collision-safe one
        if not entry_id:
            entry_id = f"entry_{int(time.time() * 1000)}_{uuid.uuid4().hex[:6]}"

        updated_budget_cat = None
        with transaction.atomic():
            entry, created = Entry.objects.update_or_create(
                entry_id=entry_id,
                defaults={
                    'tracker': tracker,
                    'date': date,
                    'type': entry_type,
                    'description': description,
                    'amount': amount_dec,
                    'remarks': remarks
                }
            )

            if budget_category_id and entry_type == 'expense':
                cat = BudgetCategory.objects.select_for_update().filter(category_id=budget_category_id).first()
                if cat:
                    BudgetExpense.objects.filter(category=cat).delete()
                    cat.expected_amount = max(Decimal('0'), (cat.expected_amount or Decimal('0')) - amount_dec)
                    cat.updated_at = int(time.time() * 1000)
                    cat.save(update_fields=['expected_amount', 'updated_at'])
                    updated_budget_cat = _serialize_budget_category(cat)

        resp = {'status': 'success', 'entry_id': entry.entry_id}
        if updated_budget_cat is not None:
            resp['budget_category'] = updated_budget_cat
        return JsonResponse(resp)
    except Tracker.DoesNotExist:
        return JsonResponse({'status': 'error', 'message': 'Tracker does not exist'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)

@require_POST
def delete_entry(request):
    try:
        data = json.loads(request.body)
        entry_id = data.get('entry_id')
        if not entry_id:
            return JsonResponse({'status': 'error', 'message': 'Entry ID is required'}, status=400)
        
        deleted_count, _ = Entry.objects.filter(entry_id=entry_id).delete()
        if deleted_count == 0:
            return JsonResponse({'status': 'error', 'message': 'Entry not found'}, status=404)
        return JsonResponse({'status': 'success', 'deleted_count': deleted_count})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)



@ensure_csrf_cookie
def notes(request):
    # Ensure default notes exist once if database is fresh (never re-seed after user deletes all)
    if not _is_seeded('seed_notes'):
        if not Note.objects.exists():
            now_ms = int(time.time() * 1000)
            Note.objects.create(
                note_id=str(now_ms),
                title="Premium Cyber Interface Specifications",
                content="We have fully implemented a futuristic, high-contrast dark space gradient matching cyber aesthetics: \n\n- Linear reflective borders: rgba(255, 255, 255, 0.15)\n- Backing ambient glowing meshes (electric blue, deep purple)\n- Neon gradient accents (#00f2fe to #a855f7)\n- Translucent glassmorphism with 3D bevel box-shadows\n\nDouble clicking format buttons injects clean wrappers immediately.",
                category="work",
                pinned=True,
                locked=False,
                checklist=json.dumps([
                    {"text": "Style active toggles with cyan glows", "done": True},
                    {"text": "Verify local database draft auto-saves", "done": True},
                    {"text": "Integrate standard copy tooltips", "done": False}
                ]),
                created_at=now_ms - 3600000,
                updated_at=now_ms - 3600000
            )
            Note.objects.create(
                note_id=str(now_ms - 1000),
                title="Creative brainstorming session notes",
                content="Spend time detailing notes with secure locking folders. Encrypted vaults can mask content details until passcode codes check out.",
                category="idea",
                pinned=False,
                locked=False,
                checklist="[]",
                created_at=now_ms - 86400000,
                updated_at=now_ms - 86400000
            )
        _mark_seeded('seed_notes')

    # Package all notes for the template
    notes_list = []
    for n in Note.objects.all():
        notes_list.append({
            'id': int(n.note_id) if str(n.note_id).isdigit() else n.note_id,
            'title': n.title,
            'content': n.content,
            'category': n.category,
            'pinned': n.pinned,
            'locked': n.locked,
            'checklist': json.loads(n.checklist) if n.checklist else [],
            'createdAt': n.created_at,
            'updatedAt': n.updated_at
        })

    context = {
        'notes_json': json.dumps(notes_list)
     }
    return render(request, 'notes.html', context)

@require_POST
def save_notes(request):
    try:
        data = json.loads(request.body)
        incoming_note_ids = [str(n['id']) for n in data]
        now_ms = int(time.time() * 1000)

        with transaction.atomic():
            _mark_seeded('seed_notes')
            # 1. Delete notes that are no longer in incoming data
            Note.objects.exclude(note_id__in=incoming_note_ids).delete()

            # 2. Update or create incoming notes
            for n_data in data:
                Note.objects.update_or_create(
                    note_id=str(n_data['id']),
                    defaults={
                        'title': n_data.get('title', ''),
                        'content': n_data.get('content', ''),
                        'category': n_data.get('category', ''),
                        'pinned': n_data.get('pinned', False),
                        'locked': n_data.get('locked', False),
                        'checklist': json.dumps(n_data.get('checklist', [])),
                        'created_at': _safe_int_ms(n_data.get('createdAt', n_data.get('id')), now_ms),
                        'updated_at': _safe_int_ms(n_data.get('updatedAt', n_data.get('id')), now_ms),
                    }
                )
        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)




@ensure_csrf_cookie
def diary(request):
    # Ensure default entries exist once if database is fresh
    if not _is_seeded('seed_diary'):
        if not DiaryEntry.objects.exists():
            today_date = date.today()
            yesterday_date = today_date - timedelta(days=1)

            DiaryEntry.objects.create(
                entry_id=str(today_date),
                date=today_date,
                title="Starting ZenDiary Reflection",
                content="Today marks the first entry into this beautiful reflection journal. The interface feels completely premium, allowing me to organize my thoughts cleanly with category tags, custom moods, and system backups. \n\nI want to focus on high impact deliverables, maintain positive habits, and capture all milestones securely.",
                mood="inspired",
                tags=json.dumps(["Sprint", "Milestone", "Vision"])
            )

            DiaryEntry.objects.create(
                entry_id=str(yesterday_date),
                date=yesterday_date,
                title="Creative brainstorming session",
                content="Spent the afternoon mapping out clean gradient tokens, CSS radial meshes, and custom interactive numpads. Excited to integrate secure local lock boxes so entries can remain completely private.",
                mood="creative",
                tags=json.dumps(["Design", "Ideas"])
            )
        _mark_seeded('seed_diary')

    # Package all diary entries for the template
    diary_dict = {}
    for entry in DiaryEntry.objects.all():
        diary_dict[str(entry.date)] = {
            'date': str(entry.date),
            'title': entry.title,
            'content': entry.content,
            'mood': entry.mood,
            'tags': json.loads(entry.tags) if entry.tags else []
        }

    context = {
        'diary_json': json.dumps(diary_dict)
    }
    return render(request, 'diary.html', context)

@require_POST
def save_diary(request):
    try:
        data = json.loads(request.body)
        incoming_dates = list(data.keys())

        with transaction.atomic():
            _mark_seeded('seed_diary')
            # 1. Delete entries that are no longer in incoming data
            DiaryEntry.objects.exclude(entry_id__in=incoming_dates).delete()

            # 2. Update or create incoming entries
            for date_str, entry_data in data.items():
                parsed_date = datetime.strptime(date_str, "%Y-%m-%d").date()

                DiaryEntry.objects.update_or_create(
                    entry_id=date_str,
                    defaults={
                        'date': parsed_date,
                        'title': entry_data.get('title', ''),
                        'content': entry_data.get('content', ''),
                        'mood': entry_data.get('mood', ''),
                        'tags': json.dumps(entry_data.get('tags', []))
                    }
                )
        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)




@ensure_csrf_cookie
def todo(request):
    # Ensure default entries exist once if database is fresh
    if not _is_seeded('seed_todos'):
        if not TodoTask.objects.exists():
            now_ms = int(time.time() * 1000)
            TodoTask.objects.create(
                task_id=str(now_ms),
                title="Design premium dashboard layout",
                description="Create a glassmorphic 3-column dashboard layout with glowing meshes and custom styling.",
                completed=False,
                due_date=None,
                priority="high",
                category="Work",
                created_at=now_ms,
                updated_at=now_ms
            )
            TodoTask.objects.create(
                task_id=str(now_ms - 1000),
                title="Configure cloud databases",
                description="Set up Postgres backups, replication, and connection pooling for production scale.",
                completed=True,
                due_date=None,
                priority="medium",
                category="Database",
                created_at=now_ms - 86400000,
                updated_at=now_ms - 86400000
            )
            TodoTask.objects.create(
                task_id=str(now_ms - 2000),
                title="Draft next sprint plan",
                description="Detail user stories, point estimates, and assign tickets for upcoming sprint.",
                completed=False,
                due_date=None,
                priority="low",
                category="Planning",
                created_at=now_ms - 172800000,
                updated_at=now_ms - 172800000
            )
        _mark_seeded('seed_todos')

    # Package all todos
    todo_list = []
    for t in TodoTask.objects.all():
        todo_list.append({
            'id': t.task_id,
            'title': t.title,
            'description': t.description,
            'completed': t.completed,
            'dueDate': str(t.due_date) if t.due_date else '',
            'priority': t.priority,
            'category': t.category,
            'createdAt': t.created_at,
            'updatedAt': t.updated_at
        })

    context = {
        'todos_json': json.dumps(todo_list)
    }
    return render(request, 'todo.html', context)


@require_POST
def save_todos(request):
    try:
        data = json.loads(request.body)
        incoming_task_ids = [str(t['id']) for t in data]
        now_ms = int(time.time() * 1000)

        with transaction.atomic():
            _mark_seeded('seed_todos')
            # Delete tasks that are no longer in incoming data
            TodoTask.objects.exclude(task_id__in=incoming_task_ids).delete()

            # Update or create incoming tasks
            for t_data in data:
                due_date_str = t_data.get('dueDate')
                due_date = None
                if due_date_str:
                    try:
                        due_date = datetime.strptime(due_date_str, "%Y-%m-%d").date()
                    except Exception:
                        due_date = None

                TodoTask.objects.update_or_create(
                    task_id=str(t_data['id']),
                    defaults={
                        'title': t_data['title'],
                        'description': t_data.get('description', ''),
                        'completed': t_data.get('completed', False),
                        'due_date': due_date,
                        'priority': t_data.get('priority', 'medium'),
                        'category': t_data.get('category', 'Inbox'),
                        'created_at': _safe_int_ms(t_data.get('createdAt', t_data['id']), now_ms),
                        'updated_at': _safe_int_ms(t_data.get('updatedAt', t_data['id']), now_ms),
                    }
                )
        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)



@require_POST
def toggle_todo(request):
    try:
        data = json.loads(request.body)
        task_id = str(data.get('id', '')).strip()
        if not task_id:
            return JsonResponse({'status': 'error', 'message': 'Task ID is required'}, status=400)

        task = TodoTask.objects.get(task_id=task_id)
        if 'completed' in data:
            task.completed = bool(data['completed'])
        else:
            task.completed = not task.completed
        task.updated_at = int(time.time() * 1000)
        task.save(update_fields=['completed', 'updated_at'])

        total_todos = TodoTask.objects.count()
        completed_todos = TodoTask.objects.filter(completed=True).count()
        todo_progress = int(round((completed_todos / total_todos) * 100)) if total_todos > 0 else 0

        return JsonResponse({
            'status': 'success',
            'id': task.task_id,
            'completed': task.completed,
            'total_todos': total_todos,
            'completed_todos': completed_todos,
            'todo_progress': todo_progress,
        })
    except TodoTask.DoesNotExist:
        return JsonResponse({'status': 'error', 'message': 'Task not found'}, status=404)
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


def login_view(request):
    if request.session.get('is_logged_in'):
        return redirect('/')

    error = None
    if request.method == 'POST':
        password = request.POST.get('password', '')
        if verify_app_password(password):
            request.session['is_logged_in'] = True
            return redirect('/')
        else:
            error = 'Incorrect password. Access denied.'

    return render(request, 'login.html', {'error': error})

def logout_view(request):
    request.session['is_logged_in'] = False
    return redirect('/login/')


@ensure_csrf_cookie
def settings_view(request):
    summary = {}
    for d in HabitProgress.objects.values_list('date', flat=True):
        if d and len(d) >= 7:
            ym = d[:7]
            summary[ym] = summary.get(ym, 0) + 1
    context = {
        'consistency_summary_json': json.dumps(summary),
    }
    return render(request, 'settings.html', context)


@require_POST
def delete_consistency_month_data(request):
    try:
        data = json.loads(request.body)
        month = int(data.get('month'))
        year = int(data.get('year'))
    except (json.JSONDecodeError, TypeError, ValueError):
        return JsonResponse({'status': 'error', 'message': 'Valid month and year are required.'}, status=400)

    if not (1 <= month <= 12) or not (2000 <= year <= 2100):
        return JsonResponse({'status': 'error', 'message': 'Month must be 1–12 and year must be 2000–2100.'}, status=400)

    ym_key = f"{year:04d}-{month:02d}"
    deleted_count, _ = HabitProgress.objects.filter(date__startswith=f"{ym_key}-").delete()
    return JsonResponse({
        'status': 'success',
        'month': month,
        'year': year,
        'key': ym_key,
        'deleted_count': deleted_count,
    })


@require_POST
def change_password(request):
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, TypeError):
        data = request.POST

    current_password = data.get('current_password', '')
    new_password = data.get('new_password', '')
    confirm_password = data.get('confirm_password', '')

    if not current_password or not new_password or not confirm_password:
        return JsonResponse(
            {'status': 'error', 'message': 'All password fields are required.'},
            status=400,
        )

    if not verify_app_password(current_password):
        return JsonResponse(
            {'status': 'error', 'message': 'Current password is incorrect.'},
            status=400,
        )

    if len(new_password) < 4:
        return JsonResponse(
            {'status': 'error', 'message': 'New password must be at least 4 characters.'},
            status=400,
        )

    if new_password != confirm_password:
        return JsonResponse(
            {'status': 'error', 'message': 'New password and confirm password do not match.'},
            status=400,
        )

    set_app_password(new_password)
    return JsonResponse({'status': 'success', 'message': 'Password changed successfully.'})


ALLOWED_BG_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.webp', '.gif', '.bmp', '.avif'}
MAX_BG_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB


def _backgrounds_dir():
    bg_dir = Path(settings.MEDIA_ROOT) / 'backgrounds'
    bg_dir.mkdir(parents=True, exist_ok=True)
    return bg_dir


def _delete_previous_backgrounds(keep_filename=None):
    bg_dir = _backgrounds_dir()
    AppSetting.objects.filter(key='background_image').delete()

    for entry in bg_dir.iterdir():
        if entry.is_file() and entry.name != keep_filename:
            entry.unlink(missing_ok=True)


@require_POST
def upload_background_image(request):
    if request.POST.get('action') == 'clear':
        return clear_background_image(request)

    uploaded = request.FILES.get('image')
    if not uploaded:
        return JsonResponse({'status': 'error', 'message': 'Please select an image file to upload.'}, status=400)

    ext = Path(uploaded.name or '').suffix.lower()
    if ext not in ALLOWED_BG_EXTENSIONS:
        return JsonResponse(
            {'status': 'error', 'message': 'Unsupported image format. Use JPG, PNG, WEBP, GIF, BMP, or AVIF.'},
            status=400,
        )

    if uploaded.size > MAX_BG_IMAGE_BYTES:
        return JsonResponse({'status': 'error', 'message': 'Image file size must be 10 MB or smaller.'}, status=400)

    bg_dir = _backgrounds_dir()
    filename = f"bg_{int(time.time() * 1000)}_{time.monotonic_ns() % 100000}{ext}"
    target_path = bg_dir / filename

    with open(target_path, 'wb') as destination:
        for chunk in uploaded.chunks():
            destination.write(chunk)

    _delete_previous_backgrounds(keep_filename=filename)

    return JsonResponse({
        'status': 'success',
        'background_url': f'/media/backgrounds/{filename}',
        'message': 'Background image updated.',
    })


@require_POST
def clear_background_image(request):
    _delete_previous_backgrounds(keep_filename=None)
    return JsonResponse({
        'status': 'success',
        'background_url': '',
        'message': 'Background image removed.',
    })


def serve_background_image(request, filename):
    safe_name = Path(filename).name
    if not safe_name or safe_name != filename:
        raise Http404('Invalid background path.')

    file_path = _backgrounds_dir() / safe_name
    if not file_path.is_file():
        raise Http404('Background image not found.')

    content_type, _ = mimetypes.guess_type(str(file_path))
    response = HttpResponse(file_path.read_bytes(), content_type=content_type or 'application/octet-stream')
    response['Cache-Control'] = 'public, max-age=31536000'
    return response

@ensure_csrf_cookie
def reminder(request):
    # Pre-populate a reminder once if database is fresh
    if not _is_seeded('seed_reminders'):
        if not Reminder.objects.exists():
            now_ms = int(time.time() * 1000)
            Reminder.objects.create(
                reminder_id=str(now_ms),
                title="Review Workspace Design",
                date=date.today(),
                time=dt_time(18, 0),
                created_at=now_ms,
                updated_at=now_ms
            )
        _mark_seeded('seed_reminders')

    reminders_list = []
    for r in Reminder.objects.all():
        reminders_list.append({
            'id': r.reminder_id,
            'title': r.title,
            'date': str(r.date),
            'time': r.time.strftime('%H:%M'),
            'repeatNextYear': r.repeat_next_year,
            'createdAt': r.created_at,
            'updatedAt': r.updated_at
        })

    context = {
        'reminders_json': json.dumps(reminders_list)
    }
    return render(request, 'reminder.html', context)

@require_POST
def save_reminders(request):
    try:
        data = json.loads(request.body)
        incoming_ids = [str(r['id']) for r in data]
        now_ms = int(time.time() * 1000)

        with transaction.atomic():
            _mark_seeded('seed_reminders')
            # Delete reminders not in incoming list
            Reminder.objects.exclude(reminder_id__in=incoming_ids).delete()

            # Update or create incoming reminders
            for r_data in data:
                date_val = datetime.strptime(r_data['date'], "%Y-%m-%d").date()
                time_str = r_data['time']
                try:
                    time_val = datetime.strptime(time_str, "%H:%M").time()
                except Exception:
                    time_val = datetime.strptime(time_str, "%H:%M:%S").time()

                Reminder.objects.update_or_create(
                    reminder_id=str(r_data['id']),
                    defaults={
                        'title': r_data['title'],
                        'date': date_val,
                        'time': time_val,
                        'repeat_next_year': bool(r_data.get('repeatNextYear', False)),
                        'created_at': _safe_int_ms(r_data.get('createdAt', r_data['id']), now_ms),
                        'updated_at': _safe_int_ms(r_data.get('updatedAt', r_data['id']), now_ms),
                    }
                )
        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)




@ensure_csrf_cookie
def task(request):
    # 1. Pre-populate categories once if database is fresh
    if not _is_seeded('seed_habit_categories'):
        if not HabitCategory.objects.exists():
            HabitCategory.objects.create(category_id='cat_health', name='Health', color='emerald')
            HabitCategory.objects.create(category_id='cat_work', name='Work', color='blue')
            HabitCategory.objects.create(category_id='cat_learning', name='Learning', color='purple')
            HabitCategory.objects.create(category_id='cat_mind', name='Mind', color='cyan')
            HabitCategory.objects.create(category_id='cat_personal', name='Personal', color='pink')
            HabitCategory.objects.create(category_id='cat_other', name='Other', color='gray')
        _mark_seeded('seed_habit_categories')

    # 2. Pre-populate default habits once if database is fresh
    if not _is_seeded('seed_habits'):
        if not Habit.objects.exists():
            today_str = date.today().strftime('%Y-%m-%d')
            now_ms = int(time.time() * 1000)
            Habit.objects.create(habit_id=f"habit_{now_ms}", title="30-Minute Workout", category="Health", created_at=today_str)
            Habit.objects.create(habit_id=f"habit_{now_ms+1}", title="Read 10 Pages of a Book", category="Learning", created_at=today_str)
            Habit.objects.create(habit_id=f"habit_{now_ms+2}", title="Morning Reflection & Breathing", category="Mind", created_at=today_str)
            Habit.objects.create(habit_id=f"habit_{now_ms+3}", title="Review Tasks & Log Expenses", category="Work", created_at=today_str)
        _mark_seeded('seed_habits')

    # 3. Load categories from DB
    categories_list = []
    for c in HabitCategory.objects.all():
        categories_list.append({
            'id': c.category_id,
            'name': c.name,
            'color': c.color
        })

    # 4. Load habits from DB
    tasks_list = []
    for h in Habit.objects.all():
        tasks_list.append({
            'id': h.habit_id,
            'title': h.title,
            'category': h.category,
            'createdAt': h.created_at
        })

    # 5. Load progress history from DB
    history_dict = defaultdict(list)
    for p in HabitProgress.objects.all():
        history_dict[p.date].append(p.habit_id)

    context = {
        'categories_json': json.dumps(categories_list),
        'tasks_json': json.dumps(tasks_list),
        'history_json': json.dumps(dict(history_dict))
    }
    return render(request, 'task.html', context)


@require_POST
def save_task_state(request):
    try:
        data = json.loads(request.body)
        
        incoming_categories = data.get('categories', [])
        incoming_cat_ids = [str(c['id']) for c in incoming_categories]
        incoming_tasks = data.get('tasks', [])
        incoming_task_ids = [str(t['id']) for t in incoming_tasks]
        valid_task_id_set = set(incoming_task_ids)
        incoming_history = data.get('history', {})

        with transaction.atomic():
            _mark_seeded('seed_habit_categories')
            _mark_seeded('seed_habits')

            # 1. Update/Save categories
            HabitCategory.objects.exclude(category_id__in=incoming_cat_ids).delete()
            for cat in incoming_categories:
                HabitCategory.objects.update_or_create(
                    category_id=str(cat['id']),
                    defaults={
                        'name': cat['name'],
                        'color': cat.get('color', 'blue')
                    }
                )

            # 2. Update/Save habits (tasks)
            Habit.objects.exclude(habit_id__in=incoming_task_ids).delete()
            for t in incoming_tasks:
                Habit.objects.update_or_create(
                    habit_id=str(t['id']),
                    defaults={
                        'title': t['title'],
                        'category': t['category'],
                        'created_at': t.get('createdAt', '')
                    }
                )

            # 3. Atomically replace progress history logs (deduplicated + bulk_create)
            HabitProgress.objects.all().delete()
            seen_pairs = set()
            to_create = []
            for date_str, habit_ids in incoming_history.items():
                for h_id in habit_ids:
                    h_id_str = str(h_id)
                    pair = (h_id_str, str(date_str))
                    if h_id_str in valid_task_id_set and pair not in seen_pairs:
                        seen_pairs.add(pair)
                        to_create.append(HabitProgress(habit_id=h_id_str, date=str(date_str)))
            if to_create:
                HabitProgress.objects.bulk_create(to_create, ignore_conflicts=True)

        return JsonResponse({'status': 'success'})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


DEFAULT_JOB_LOCATIONS = ['Kerala', 'Bangalore', 'UAE', 'Saudi Arabia', 'Qatar']
VALID_JOB_STATUSES = [choice[0] for choice in JobOpportunity.STATUS_CHOICES]


def _serialize_job(job):
    return {
        'id': job.job_id,
        'title': job.title,
        'company': job.company,
        'experience': job.experience,
        'salary': job.salary,
        'place': job.place,
        'location_id': job.location_id,
        'location': job.location.name if job.location else '',
        'description': job.description,
        'application_link': job.application_link,
        'is_selected': job.is_selected,
        'status': job.status,
        'created_at': job.created_at,
        'updated_at': job.updated_at,
    }


@ensure_csrf_cookie
def job_tracker(request):
    if not _is_seeded('seed_job_locations'):
        if not JobLocation.objects.exists():
            for loc_name in DEFAULT_JOB_LOCATIONS:
                JobLocation.objects.get_or_create(name=loc_name)
        _mark_seeded('seed_job_locations')

    locations_list = [
        {'id': loc.id, 'name': loc.name}
        for loc in JobLocation.objects.all()
    ]
    jobs_list = [
        _serialize_job(job)
        for job in JobOpportunity.objects.select_related('location').all()
    ]

    context = {
        'locations_json': json.dumps(locations_list),
        'jobs_json': json.dumps(jobs_list),
    }
    return render(request, 'jobtarck.html', context)


@require_POST
def add_job_location(request):
    try:
        data = json.loads(request.body)
        name = (data.get('name') or '').strip()
        if not name:
            return JsonResponse({'status': 'error', 'message': 'Location name is required.'}, status=400)

        existing = JobLocation.objects.filter(name__iexact=name).first()
        if existing:
            return JsonResponse({'status': 'error', 'message': f'Location "{existing.name}" already exists.'}, status=400)

        loc = JobLocation.objects.create(name=name)
        return JsonResponse({'status': 'success', 'location': {'id': loc.id, 'name': loc.name}})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def delete_job_location(request):
    try:
        data = json.loads(request.body)
        location_id = data.get('id')
        if not location_id:
            return JsonResponse({'status': 'error', 'message': 'Location ID is required.'}, status=400)

        loc = JobLocation.objects.filter(id=location_id).first()
        if not loc:
            return JsonResponse({'status': 'error', 'message': 'Location not found.'}, status=404)

        if JobOpportunity.objects.filter(location=loc).exists():
            return JsonResponse(
                {'status': 'error', 'message': f'Cannot delete "{loc.name}" because it has linked jobs.'},
                status=400,
            )

        _mark_seeded('seed_job_locations')
        loc.delete()
        return JsonResponse({'status': 'success', 'id': location_id})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def save_job(request):
    try:
        data = json.loads(request.body)
        job_id = (data.get('id') or '').strip()
        title = (data.get('title') or '').strip()
        company = (data.get('company') or '').strip()
        experience = (data.get('experience') or '').strip()
        salary = (data.get('salary') or '').strip()
        place = (data.get('place') or '').strip()
        location_id = data.get('location_id')
        location_name = (data.get('location_name') or '').strip()
        description = (data.get('description') or '').strip()
        application_link = (data.get('application_link') or '').strip()

        location_obj = None
        if location_id:
            location_obj = JobLocation.objects.filter(id=location_id).first()
        if not location_obj and location_name:
            location_obj = JobLocation.objects.filter(name__iexact=location_name).first()
            if not location_obj:
                location_obj = JobLocation.objects.create(name=location_name)

        if title and company:
            dup_qs = JobOpportunity.objects.filter(
                title__iexact=title,
                company__iexact=company,
                location=location_obj,
            )
            if job_id:
                dup_qs = dup_qs.exclude(job_id=job_id)
            if dup_qs.exists():
                return JsonResponse(
                    {'status': 'error', 'message': 'A duplicate job with the same title, company, and location already exists.'},
                    status=400,
                )

        now_ms = int(time.time() * 1000)
        if job_id:
            job = JobOpportunity.objects.filter(job_id=job_id).first()
            if not job:
                return JsonResponse({'status': 'error', 'message': 'Job not found.'}, status=404)
            job.title = title
            job.company = company
            job.experience = experience
            job.salary = salary
            job.place = place
            job.location = location_obj
            job.description = description
            job.application_link = application_link
            job.updated_at = now_ms
            job.save()
        else:
            job = JobOpportunity.objects.create(
                job_id=f"job_{now_ms}_{uuid.uuid4().hex[:6]}",
                title=title,
                company=company,
                experience=experience,
                salary=salary,
                place=place,
                location=location_obj,
                description=description,
                application_link=application_link,
                is_selected=False,
                status='Not Applied',
                created_at=now_ms,
                updated_at=now_ms,
            )

        return JsonResponse({'status': 'success', 'job': _serialize_job(job)})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def toggle_job_select(request):
    try:
        data = json.loads(request.body)
        job_id = (data.get('id') or '').strip()
        job = JobOpportunity.objects.filter(job_id=job_id).first()
        if not job:
            return JsonResponse({'status': 'error', 'message': 'Job not found.'}, status=404)

        if 'is_selected' in data:
            job.is_selected = bool(data.get('is_selected'))
        else:
            job.is_selected = not job.is_selected
        job.updated_at = int(time.time() * 1000)
        job.save(update_fields=['is_selected', 'updated_at'])

        return JsonResponse({'status': 'success', 'id': job.job_id, 'is_selected': job.is_selected})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def update_job_status(request):
    try:
        data = json.loads(request.body)
        job_id = (data.get('id') or '').strip()
        new_status = (data.get('status') or '').strip()
        if new_status not in VALID_JOB_STATUSES:
            return JsonResponse({'status': 'error', 'message': 'Invalid application status.'}, status=400)

        job = JobOpportunity.objects.filter(job_id=job_id).first()
        if not job:
            return JsonResponse({'status': 'error', 'message': 'Job not found.'}, status=404)

        job.status = new_status
        job.updated_at = int(time.time() * 1000)
        job.save(update_fields=['status', 'updated_at'])

        return JsonResponse({'status': 'success', 'id': job.job_id, 'application_status': job.status})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def delete_job(request):
    try:
        data = json.loads(request.body)
        job_id = (data.get('id') or '').strip()
        if not job_id:
            return JsonResponse({'status': 'error', 'message': 'Job ID is required.'}, status=400)

        deleted_count, _ = JobOpportunity.objects.filter(job_id=job_id).delete()
        if deleted_count == 0:
            return JsonResponse({'status': 'error', 'message': 'Job not found.'}, status=404)

        return JsonResponse({'status': 'success', 'id': job_id})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


def _serialize_budget_category(cat):
    return {
        'id': cat.category_id,
        'name': cat.name,
        'expected_amount': float(cat.expected_amount),
        'currency': cat.currency or 'INR',
        'created_at': cat.created_at,
        'updated_at': cat.updated_at,
    }


def _serialize_budget_expense(exp):
    return {
        'id': exp.expense_id,
        'category_id': exp.category_id,
        'category_name': exp.category.name,
        'currency': exp.category.currency or 'INR',
        'title': exp.title,
        'amount': float(exp.amount),
        'date': str(exp.date),
        'note': exp.note,
        'created_at': exp.created_at,
        'updated_at': exp.updated_at,
    }


@ensure_csrf_cookie
def budget_tracker(request):
    categories_list = [_serialize_budget_category(c) for c in BudgetCategory.objects.all()]
    expenses_list = [
        _serialize_budget_expense(e)
        for e in BudgetExpense.objects.select_related('category').all()
    ]
    expense_trackers = [
        {'id': t.tracker_id, 'name': t.name, 'currency': t.currency or 'INR'}
        for t in Tracker.objects.all()
    ]
    today = date.today()
    context = {
        'budget_categories_json': json.dumps(categories_list),
        'budget_expenses_json': json.dumps(expenses_list),
        'expense_trackers_json': json.dumps(expense_trackers),
        'today_str': today.strftime('%Y-%m-%d'),
        'current_month_str': today.strftime('%Y-%m'),
    }
    return render(request, 'budgettrack.html', context)


@require_POST
def save_budget_category(request):
    try:
        data = json.loads(request.body)
        cat_id = (data.get('id') or '').strip()
        name = (data.get('name') or '').strip()
        if not name:
            return JsonResponse({'status': 'error', 'message': 'Category name is required.'}, status=400)

        try:
            expected_amount = Decimal(str(data.get('expected_amount', 0)))
        except (InvalidOperation, ValueError, TypeError):
            return JsonResponse({'status': 'error', 'message': 'Expected amount must be a valid number.'}, status=400)

        if expected_amount < 0:
            return JsonResponse({'status': 'error', 'message': 'Expected amount cannot be negative.'}, status=400)

        dup_qs = BudgetCategory.objects.filter(name__iexact=name)
        if cat_id:
            dup_qs = dup_qs.exclude(category_id=cat_id)
        if dup_qs.exists():
            return JsonResponse({'status': 'error', 'message': 'A category with this name already exists.'}, status=400)

        currency = (data.get('currency') or 'INR').strip().upper()
        if currency not in {'INR', 'USD', 'AED', 'EUR'}:
            currency = 'INR'

        now_ms = int(time.time() * 1000)
        if cat_id:
            cat = BudgetCategory.objects.filter(category_id=cat_id).first()
            if not cat:
                return JsonResponse({'status': 'error', 'message': 'Budget category not found.'}, status=404)
            cat.name = name
            cat.expected_amount = expected_amount
            cat.currency = currency
            cat.updated_at = now_ms
            cat.save()
        else:
            cat = BudgetCategory.objects.create(
                category_id=f"bcat_{now_ms}_{time.monotonic_ns() % 10000}",
                name=name,
                expected_amount=expected_amount,
                currency=currency,
                created_at=now_ms,
                updated_at=now_ms,
            )

        return JsonResponse({'status': 'success', 'category': _serialize_budget_category(cat)})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def delete_budget_category(request):
    try:
        data = json.loads(request.body)
        cat_id = (data.get('id') or '').strip()
        if not cat_id:
            return JsonResponse({'status': 'error', 'message': 'Category ID is required.'}, status=400)

        deleted_count, _ = BudgetCategory.objects.filter(category_id=cat_id).delete()
        if deleted_count == 0:
            return JsonResponse({'status': 'error', 'message': 'Budget category not found.'}, status=404)

        return JsonResponse({'status': 'success', 'id': cat_id})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def reset_budget_category(request):
    try:
        data = json.loads(request.body)
        cat_id = (data.get('id') or '').strip()
        if not cat_id:
            return JsonResponse({'status': 'error', 'message': 'Category ID is required.'}, status=400)

        category = BudgetCategory.objects.filter(category_id=cat_id).first()
        if not category:
            return JsonResponse({'status': 'error', 'message': 'Budget category not found.'}, status=404)

        deleted_count, _ = BudgetExpense.objects.filter(category=category).delete()
        category.expected_amount = Decimal('0')
        category.updated_at = int(time.time() * 1000)
        category.save(update_fields=['expected_amount', 'updated_at'])
        return JsonResponse({
            'status': 'success',
            'id': cat_id,
            'deleted_count': deleted_count,
            'category': _serialize_budget_category(category),
        })
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def save_budget_expense(request):
    try:
        data = json.loads(request.body)
        expense_id = (data.get('id') or '').strip()
        category_id = (data.get('category_id') or '').strip()
        title = (data.get('title') or '').strip()
        note = (data.get('note') or '').strip()
        date_str = (data.get('date') or '').strip() or date.today().strftime('%Y-%m-%d')

        if not category_id:
            return JsonResponse({'status': 'error', 'message': 'Please choose a category.'}, status=400)
        category = BudgetCategory.objects.filter(category_id=category_id).first()
        if not category:
            return JsonResponse({'status': 'error', 'message': 'Selected category does not exist.'}, status=404)

        if not title:
            return JsonResponse({'status': 'error', 'message': 'Description/title is required.'}, status=400)

        try:
            amount = Decimal(str(data.get('amount', 0)))
        except (InvalidOperation, ValueError, TypeError):
            return JsonResponse({'status': 'error', 'message': 'Amount must be a valid number.'}, status=400)

        if amount <= 0:
            return JsonResponse({'status': 'error', 'message': 'Amount must be greater than zero.'}, status=400)

        try:
            parsed_date = datetime.strptime(date_str, '%Y-%m-%d').date()
        except ValueError:
            return JsonResponse({'status': 'error', 'message': 'Invalid date format (YYYY-MM-DD expected).'}, status=400)

        now_ms = int(time.time() * 1000)
        if expense_id:
            exp = BudgetExpense.objects.filter(expense_id=expense_id).first()
            if not exp:
                return JsonResponse({'status': 'error', 'message': 'Budget spend entry not found.'}, status=404)
            exp.category = category
            exp.title = title
            exp.amount = amount
            exp.date = parsed_date
            exp.note = note
            exp.updated_at = now_ms
            exp.save()
        else:
            exp = BudgetExpense.objects.create(
                expense_id=f"bexp_{now_ms}_{time.monotonic_ns() % 10000}",
                category=category,
                title=title,
                amount=amount,
                date=parsed_date,
                note=note,
                created_at=now_ms,
                updated_at=now_ms,
            )

        return JsonResponse({'status': 'success', 'expense': _serialize_budget_expense(exp)})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def delete_budget_expense(request):
    try:
        data = json.loads(request.body)
        expense_id = (data.get('id') or '').strip()
        if not expense_id:
            return JsonResponse({'status': 'error', 'message': 'Expense ID is required.'}, status=400)

        deleted_count, _ = BudgetExpense.objects.filter(expense_id=expense_id).delete()
        if deleted_count == 0:
            return JsonResponse({'status': 'error', 'message': 'Budget spend entry not found.'}, status=404)

        return JsonResponse({'status': 'success', 'id': expense_id})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


def _serialize_timeline_entry(item):
    return {
        'id': item.entry_id,
        'date': str(item.date) if item.date else '',
        'title': item.title,
        'content': item.content,
        'tag': item.tag,
        'created_at': item.created_at,
        'updated_at': item.updated_at,
    }


@ensure_csrf_cookie
def timeline(request):
    items = [_serialize_timeline_entry(item) for item in TimelineEntry.objects.all()]
    context = {
        'timeline_json': json.dumps(items),
        'today_str': date.today().strftime('%Y-%m-%d'),
    }
    return render(request, 'timeline.html', context)


@require_POST
def save_timeline_entry(request):
    try:
        data = json.loads(request.body)
        entry_id = (data.get('id') or '').strip()
        date_str = (data.get('date') or '').strip()
        title = (data.get('title') or '').strip()
        content = (data.get('content') or '').strip()
        tag = (data.get('tag') or '').strip()[:60]

        parsed_date = None
        if date_str:
            try:
                parsed_date = datetime.strptime(date_str, '%Y-%m-%d').date()
            except ValueError:
                return JsonResponse({'status': 'error', 'message': 'Invalid date format (YYYY-MM-DD expected).'}, status=400)

        now_ms = int(time.time() * 1000)
        if entry_id:
            item = TimelineEntry.objects.filter(entry_id=entry_id).first()
            if not item:
                return JsonResponse({'status': 'error', 'message': 'Timeline entry not found.'}, status=404)
            item.date = parsed_date
            item.title = title
            item.content = content
            item.tag = tag
            item.updated_at = now_ms
            item.save()
        else:
            item = TimelineEntry.objects.create(
                entry_id=f"tl_{now_ms}_{uuid.uuid4().hex[:6]}",
                date=parsed_date,
                title=title,
                content=content,
                tag=tag,
                created_at=now_ms,
                updated_at=now_ms,
            )

        return JsonResponse({'status': 'success', 'entry': _serialize_timeline_entry(item)})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)


@require_POST
def delete_timeline_entry(request):
    try:
        data = json.loads(request.body)
        entry_id = (data.get('id') or '').strip()
        if not entry_id:
            return JsonResponse({'status': 'error', 'message': 'Entry ID is required.'}, status=400)

        deleted_count, _ = TimelineEntry.objects.filter(entry_id=entry_id).delete()
        if deleted_count == 0:
            return JsonResponse({'status': 'error', 'message': 'Timeline entry not found.'}, status=404)

        return JsonResponse({'status': 'success', 'id': entry_id})
    except Exception as e:
        return JsonResponse({'status': 'error', 'message': str(e)}, status=400)