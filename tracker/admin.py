from django.contrib import admin
from .models import Tracker, Entry, Note, TimelineEntry

# Register your models here.
admin.site.register(Tracker)
admin.site.register(Entry)
admin.site.register(Note)
admin.site.register(TimelineEntry)
