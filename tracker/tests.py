import json
import tempfile
from pathlib import Path
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings


class AuthAndSettingsTests(TestCase):
    def test_login_page_has_password_field_without_numpad(self):
        resp = self.client.get('/login/')
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('id="password-input"', html)
        self.assertIn('toggleLoginPassword()', html)
        self.assertNotIn('pressKey(', html)
        self.assertNotIn('dot-indicator', html)

    def test_login_default_password_and_invalid_password(self):
        bad_resp = self.client.post('/login/', {'password': 'wrong'})
        self.assertEqual(bad_resp.status_code, 200)
        self.assertIn('Incorrect password', bad_resp.content.decode('utf-8'))

        good_resp = self.client.post('/login/', {'password': '62426'})
        self.assertRedirects(good_resp, '/')

    def test_settings_page_and_all_routes_profile_menu(self):
        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        resp = self.client.get('/settings/')
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        self.assertIn('id="sidebar"', html)
        self.assertIn('id="current-password"', html)
        self.assertIn('id="new-password"', html)
        self.assertIn('id="confirm-password"', html)
        self.assertEqual(html.count('onclick="toggleFieldVisibility('), 3)

        routes = ['/', '/expense/', '/money-check/', '/split/', '/notes/', '/diary/', '/todo/', '/task/', '/reminder/', '/settings/']
        for route in routes:
            page = self.client.get(route)
            self.assertEqual(page.status_code, 200)
            page_html = page.content.decode('utf-8')
            self.assertIn('href="/settings/"', page_html)
            self.assertNotIn('id="settings-modal"', page_html)
            self.assertIn('id="logout-modal"', page_html)

    def test_change_password_flow(self):
        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        # Wrong current password
        res_bad = self.client.post(
            '/api/change_password/',
            data=json.dumps({
                'current_password': 'wrong',
                'new_password': 'newpass123',
                'confirm_password': 'newpass123',
            }),
            content_type='application/json',
        )
        self.assertEqual(res_bad.status_code, 400)

        # Mismatched confirm password
        res_mismatch = self.client.post(
            '/api/change_password/',
            data=json.dumps({
                'current_password': '62426',
                'new_password': 'newpass123',
                'confirm_password': 'different',
            }),
            content_type='application/json',
        )
        self.assertEqual(res_mismatch.status_code, 400)

        # Successful password change
        res_ok = self.client.post(
            '/api/change_password/',
            data=json.dumps({
                'current_password': '62426',
                'new_password': 'myNewSecret99',
                'confirm_password': 'myNewSecret99',
            }),
            content_type='application/json',
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.json().get('status'), 'success')

        # Logout and verify old password fails while new password works
        self.client.get('/logout/')
        old_login = self.client.post('/login/', {'password': '62426'})
        self.assertEqual(old_login.status_code, 200)
        self.assertIn('Incorrect password', old_login.content.decode('utf-8'))

        new_login = self.client.post('/login/', {'password': 'myNewSecret99'})
        self.assertRedirects(new_login, '/')

    def test_reminder_next_year_checkbox_and_persistence(self):
        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        resp = self.client.get('/reminder/')
        self.assertEqual(resp.status_code, 200)
        self.assertIn('id="rem-next-year"', resp.content.decode('utf-8'))

        payload = [
            {
                'id': 'rem_1001',
                'title': 'Annual Tax Filing',
                'date': '2020-01-10',
                'time': '09:00',
                'repeatNextYear': True,
                'createdAt': 1001,
                'updatedAt': 1001,
            },
            {
                'id': 'rem_1002',
                'title': 'One-Time Task',
                'date': '2020-01-11',
                'time': '09:00',
                'repeatNextYear': False,
                'createdAt': 1002,
                'updatedAt': 1002,
            },
        ]
        save_res = self.client.post(
            '/api/save_reminders/',
            data=json.dumps(payload),
            content_type='application/json',
        )
        self.assertEqual(save_res.status_code, 200)

        idx = self.client.get('/')
        self.assertEqual(idx.status_code, 200)
        idx_html = idx.content.decode('utf-8')
        self.assertIn('"is_recurring": true', idx_html)
        self.assertIn('"is_recurring": false', idx_html)

    def test_money_check_removed_from_dashboard_sidebar_and_kept_in_expense(self):
        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        dash_html = self.client.get('/').content.decode('utf-8')
        settings_html = self.client.get('/settings/').content.decode('utf-8')
        expense_html = self.client.get('/expense/').content.decode('utf-8')

        dash_sidebar = dash_html.split('id="sidebar"')[1].split('<!-- MAIN CONTAINER -->')[0]
        self.assertNotIn('/money-check/', dash_sidebar)
        self.assertNotIn('/money-check/', settings_html)
        self.assertIn('/money-check/', expense_html)

    def test_dashboard_reflects_all_modules_and_finance_graph(self):
        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        dash_html = self.client.get('/').content.decode('utf-8')
        for expected in [
            'Monthly Cashflow',
            'id="cashflow-tracker-select"',
            'id="cashflow-add-btn"',
            'id="cashflow-entry-modal"',
            'id="cashflow-spline-chart"',
            'id="cashflow-row-total"',
            'id="cashflow-row-expense"',
            'id="cashflow-row-pending"',
            'text-rose-400 tracking-tight',
            'Income',
            'Consistency',
            'Reminders',
            'Money Check',
            'Job Tracker',
            'Todo',
            'Notes',
            'Diary',
        ]:
            self.assertIn(expected, dash_html)
        self.assertNotIn('id="expense-chart"', dash_html)

    def test_simplified_pages_render_cleanly(self):
        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        mc_html = self.client.get('/money-check/').content.decode('utf-8')
        self.assertIn('id="btn-type-give"', mc_html)
        self.assertIn('id="btn-type-get"', mc_html)

        notes_html = self.client.get('/notes/').content.decode('utf-8')
        self.assertIn('id="note-title"', notes_html)
        self.assertNotIn('downloadNoteAsDoc', notes_html)
        self.assertNotIn('openCategoryManagerModal', notes_html)

        diary_html = self.client.get('/diary/').content.decode('utf-8')
        self.assertIn('id="entry-title"', diary_html)
        self.assertNotIn('tags-pillbox', diary_html)

    def test_job_tracker_sidebar_and_full_crud_flow(self):
        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        # Sidebar navigation links
        dash_html = self.client.get('/').content.decode('utf-8')
        self.assertIn('href="/job-tracker/"', dash_html)
        self.assertIn('Job Tracker', dash_html)
        self.assertIn('fa-briefcase', dash_html)

        # Page loads and seeds default locations
        jt_resp = self.client.get('/job-tracker/')
        self.assertEqual(jt_resp.status_code, 200)
        jt_html = jt_resp.content.decode('utf-8')
        for loc in ['Kerala', 'Bangalore', 'UAE', 'Saudi Arabia', 'Qatar']:
            self.assertIn(loc, jt_html)
        self.assertIn('id="section-all-jobs"', jt_html)
        self.assertIn('id="section-selected-jobs"', jt_html)
        self.assertIn('pos-profile-btn', jt_html)
        self.assertNotIn('Hiring Pipeline', jt_html)
        self.assertIn('openDeleteLocationModal', jt_html)
        self.assertIn('renderLinkActionButton', jt_html)
        self.assertIn('fa-eye', jt_html)
        # Ensure renderSelectedJobs uses fa-circle-minus instead of fa-check
        selected_fn = jt_html.split('function renderSelectedJobs()')[1].split('async function toggleJobSelection')[0]
        self.assertNotIn('fa-check', selected_fn)
        self.assertIn('fa-circle-minus', selected_fn)
        self.assertIn('fa-eye', selected_fn)
        self.assertIn('renderLinkActionButton', selected_fn)

        # Add custom location & prevent case-insensitive duplicate
        loc_res = self.client.post(
            '/api/jobs/location/add/',
            data=json.dumps({'name': 'Dubai'}),
            content_type='application/json',
        )
        self.assertEqual(loc_res.status_code, 200)
        dubai_id = loc_res.json()['location']['id']

        dup_loc_res = self.client.post(
            '/api/jobs/location/add/',
            data=json.dumps({'name': 'dubai'}),
            content_type='application/json',
        )
        self.assertEqual(dup_loc_res.status_code, 400)

        # Create job & prevent duplicate
        create_res = self.client.post(
            '/api/jobs/save/',
            data=json.dumps({
                'title': 'Python Engineer',
                'company': 'Acme Corp',
                'experience': '3 Years',
                'salary': '18000 AED',
                'location_id': dubai_id,
                'description': 'Django & APIs',
                'application_link': 'https://acme.example/jobs/1',
            }),
            content_type='application/json',
        )
        self.assertEqual(create_res.status_code, 200)
        job_id = create_res.json()['job']['id']

        dup_job_res = self.client.post(
            '/api/jobs/save/',
            data=json.dumps({
                'title': 'python engineer',
                'company': 'acme corp',
                'experience': '3 Years',
                'salary': '18000 AED',
                'location_id': dubai_id,
            }),
            content_type='application/json',
        )
        self.assertEqual(dup_job_res.status_code, 400)

        # Edit job
        edit_res = self.client.post(
            '/api/jobs/save/',
            data=json.dumps({
                'id': job_id,
                'title': 'Senior Python Engineer',
                'company': 'Acme Corp',
                'experience': '4 Years',
                'salary': '22000 AED',
                'location_id': dubai_id,
            }),
            content_type='application/json',
        )
        self.assertEqual(edit_res.status_code, 200)
        self.assertEqual(edit_res.json()['job']['title'], 'Senior Python Engineer')

        # Select job & verify persistence across reload
        sel_res = self.client.post(
            '/api/jobs/toggle-select/',
            data=json.dumps({'id': job_id, 'is_selected': True}),
            content_type='application/json',
        )
        self.assertEqual(sel_res.status_code, 200)
        self.assertTrue(sel_res.json()['is_selected'])

        # Update application status
        status_res = self.client.post(
            '/api/jobs/update-status/',
            data=json.dumps({'id': job_id, 'status': 'Interview'}),
            content_type='application/json',
        )
        self.assertEqual(status_res.status_code, 200)
        self.assertEqual(status_res.json()['application_status'], 'Interview')

        bad_status = self.client.post(
            '/api/jobs/update-status/',
            data=json.dumps({'id': job_id, 'status': 'Unknown'}),
            content_type='application/json',
        )
        self.assertEqual(bad_status.status_code, 400)

        # Unselect keeps original job
        unsel_res = self.client.post(
            '/api/jobs/toggle-select/',
            data=json.dumps({'id': job_id, 'is_selected': False}),
            content_type='application/json',
        )
        self.assertEqual(unsel_res.status_code, 200)
        self.assertFalse(unsel_res.json()['is_selected'])
        reload_html = self.client.get('/job-tracker/').content.decode('utf-8')
        self.assertIn('Senior Python Engineer', reload_html)

        # Delete removes permanently
        # Cannot delete location while job is linked to it
        blocked_loc_del = self.client.post(
            '/api/jobs/location/delete/',
            data=json.dumps({'id': dubai_id}),
            content_type='application/json',
        )
        self.assertEqual(blocked_loc_del.status_code, 400)

        del_res = self.client.post(
            '/api/jobs/delete/',
            data=json.dumps({'id': job_id}),
            content_type='application/json',
        )
        self.assertEqual(del_res.status_code, 200)
        after_del_html = self.client.get('/job-tracker/').content.decode('utf-8')
        self.assertNotIn('Senior Python Engineer', after_del_html)

        # Now deleting unused location succeeds
        ok_loc_del = self.client.post(
            '/api/jobs/location/delete/',
            data=json.dumps({'id': dubai_id}),
            content_type='application/json',
        )
        self.assertEqual(ok_loc_del.status_code, 200)

    def test_global_accent_theme_and_settings_picker(self):
        login_html = self.client.get('/login/').content.decode('utf-8')
        self.assertIn('--pos-accent', login_html)
        self.assertIn('posAccentColor', login_html)

        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        settings_html = self.client.get('/settings/').content.decode('utf-8')
        self.assertIn('openColorThemeModal()', settings_html)
        self.assertIn('id="color-theme-modal"', settings_html)
        self.assertIn('id="accent-swatch-grid"', settings_html)
        self.assertIn('id="settings-accent-label"', settings_html)
        self.assertIn('id="settings-accent-dots"', settings_html)
        new_theme_ids = [
            'velvet_twilight', 'emerald_forest', 'deep_ivy', 'crimson_leaf',
            'ocean_navy', 'golden_sand', 'espresso', 'jade_whisper',
            'amber_mirage', 'midnight_sakura',
            'arctic_ice', 'cobalt_pulse', 'midnight_sapphire',
            'antique_gold', 'guppie_emerald', 'carbon_lime',
        ]
        for accent_id in new_theme_ids:
            self.assertIn(f'{accent_id}:', settings_html)
            self.assertIn(f'{accent_id}:', login_html)

        for route in ['/', '/expense/', '/money-check/', '/notes/', '/diary/', '/todo/', '/task/', '/reminder/', '/job-tracker/', '/budget-tracker/', '/timeline/', '/settings/']:
            page_html = self.client.get(route).content.decode('utf-8')
            self.assertIn('POS_ACCENT_PALETTES', page_html, msg=f'Missing accent engine on {route}')
            self.assertIn('window.setAccentColor', page_html, msg=f'Missing setAccentColor on {route}')
            self.assertIn('window.toggleSidebarCollapse', page_html, msg=f'Missing sidebar toggle on {route}')
            self.assertIn('--pos-accent:', page_html, msg=f'Missing CSS accent vars on {route}')
            self.assertNotIn('#sidebar:not(:hover)', page_html, msg=f'Hover-collapsed sidebar found on {route}')
            self.assertNotIn('{{', page_html, msg=f'Unparsed template variable found on {route}')

    def test_background_image_upload_auto_delete_and_clear(self):
        with tempfile.TemporaryDirectory() as tmp_media:
            with override_settings(MEDIA_ROOT=tmp_media):
                session = self.client.session
                session['is_logged_in'] = True
                session.save()

                settings_html = self.client.get('/settings/').content.decode('utf-8')
                self.assertIn('id="bg-image-input"', settings_html)
                self.assertIn('id="remove-bg-btn"', settings_html)

                # Reject unsupported extension
                bad_file = SimpleUploadedFile('notes.txt', b'not an image', content_type='text/plain')
                bad_res = self.client.post('/api/settings/background/', {'image': bad_file})
                self.assertEqual(bad_res.status_code, 400)

                # Upload first image
                img1 = SimpleUploadedFile('wall1.png', b'\x89PNG\r\n\x1a\nfake1', content_type='image/png')
                res1 = self.client.post('/api/settings/background/', {'image': img1})
                self.assertEqual(res1.status_code, 200)
                url1 = res1.json()['background_url']
                self.assertTrue(url1.startswith('/media/backgrounds/'))
                file1 = Path(tmp_media) / 'backgrounds' / Path(url1).name
                self.assertTrue(file1.is_file())

                # Verify not stored in DB and pages render the background URL
                from .models import AppSetting
                self.assertFalse(AppSetting.objects.filter(key='background_image').exists())
                for route in ['/', '/settings/', '/expense/']:
                    self.assertIn(url1, self.client.get(route).content.decode('utf-8'))
                served = self.client.get(url1)
                self.assertEqual(served.status_code, 200)
                self.assertEqual(served.content, b'\x89PNG\r\n\x1a\nfake1')

                # Verify logged-out login page also displays background and can fetch media
                self.client.get('/logout/')
                self.assertIn(url1, self.client.get('/login/').content.decode('utf-8'))
                self.assertEqual(self.client.get(url1).status_code, 200)

                # Re-authenticate and upload second image -> first image auto-deleted
                session = self.client.session
                session['is_logged_in'] = True
                session.save()
                img2 = SimpleUploadedFile('wall2.jpg', b'\xff\xd8\xff\xe0fake2', content_type='image/jpeg')
                res2 = self.client.post('/api/settings/background/', {'image': img2})
                self.assertEqual(res2.status_code, 200)
                url2 = res2.json()['background_url']
                file2 = Path(tmp_media) / 'backgrounds' / Path(url2).name
                self.assertTrue(file2.is_file())
                self.assertFalse(file1.exists(), 'Previous background image should be auto-deleted on new upload.')
                self.assertFalse(AppSetting.objects.filter(key='background_image').exists())

                # Click No Image -> second image deleted, folder empty, and background cleared
                clear_res = self.client.post('/api/settings/background/clear/')
                self.assertEqual(clear_res.status_code, 200)
                self.assertEqual(clear_res.json()['background_url'], '')
                self.assertFalse(file2.exists(), 'Background image should be deleted when clearing to No Image.')
                self.assertEqual(list((Path(tmp_media) / 'backgrounds').iterdir()), [])
                self.assertFalse(AppSetting.objects.filter(key='background_image').exists())
                self.assertNotIn(url2, self.client.get('/').content.decode('utf-8'))

    def test_budget_tracker_isolated_models_and_crud(self):
        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        # Verify navigation link exists in index.html sidebar
        dash_html = self.client.get('/').content.decode('utf-8')
        dash_sidebar = dash_html.split('id="sidebar"')[1].split('<!-- MAIN CONTAINER -->')[0]
        self.assertIn('/budget-tracker/', dash_sidebar)

        # Render Budget Tracker page and verify no default categories or expenses are auto-created
        from .models import BudgetCategory, BudgetExpense, Entry, MoneyCheckRecord
        resp = self.client.get('/budget-tracker/')
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode('utf-8')
        for expected in ['Category Budget Tracker', 'id="budget-comparison-chart"', 'No budget categories yet']:
            self.assertIn(expected, html)
        self.assertEqual(BudgetCategory.objects.count(), 0)
        self.assertEqual(BudgetExpense.objects.count(), 0)

        # Confirm main Expense Tracking Entry/Tracker tables stay untouched
        initial_entry_count = Entry.objects.count()
        initial_mc_count = MoneyCheckRecord.objects.count()

        # Create custom category
        cat_res = self.client.post(
            '/api/budget/category/save/',
            data=json.dumps({'name': 'Utilities', 'expected_amount': 2500}),
            content_type='application/json',
        )
        self.assertEqual(cat_res.status_code, 200)
        cat = cat_res.json()['category']
        self.assertEqual(cat['name'], 'Utilities')
        self.assertEqual(cat['expected_amount'], 2500.0)

        # Duplicate category rejected
        dup_res = self.client.post(
            '/api/budget/category/save/',
            data=json.dumps({'name': 'utilities', 'expected_amount': 1000}),
            content_type='application/json',
        )
        self.assertEqual(dup_res.status_code, 400)

        # Edit expected amount & currency
        edit_cat_res = self.client.post(
            '/api/budget/category/save/',
            data=json.dumps({'id': cat['id'], 'name': 'Utilities & WiFi', 'expected_amount': 3200, 'currency': 'AED'}),
            content_type='application/json',
        )
        self.assertEqual(edit_cat_res.status_code, 200)
        self.assertEqual(edit_cat_res.json()['category']['expected_amount'], 3200.0)
        self.assertEqual(edit_cat_res.json()['category']['currency'], 'AED')

        # Add spend entry
        exp_res = self.client.post(
            '/api/budget/expense/save/',
            data=json.dumps({
                'category_id': cat['id'],
                'title': 'Fiber Internet Bill',
                'amount': 999.50,
                'date': '2026-12-16',
                'note': 'Monthly plan',
            }),
            content_type='application/json',
        )
        self.assertEqual(exp_res.status_code, 200)
        exp = exp_res.json()['expense']
        self.assertEqual(exp['title'], 'Fiber Internet Bill')
        self.assertEqual(exp['amount'], 999.5)

        # Verify zero leakage into other modules' tables
        self.assertEqual(Entry.objects.count(), initial_entry_count)
        self.assertEqual(MoneyCheckRecord.objects.count(), initial_mc_count)

        # Edit spend entry
        edit_exp_res = self.client.post(
            '/api/budget/expense/save/',
            data=json.dumps({
                'id': exp['id'],
                'category_id': cat['id'],
                'title': 'Fiber + Mobile Bill',
                'amount': 1400,
                'date': '2026-12-16',
                'note': 'Updated',
            }),
            content_type='application/json',
        )
        self.assertEqual(edit_exp_res.status_code, 200)
        self.assertEqual(edit_exp_res.json()['expense']['amount'], 1400.0)

        # Reset category deletes its expenses in DB while keeping the category itself
        reset_res = self.client.post(
            '/api/budget/category/reset/',
            data=json.dumps({'id': cat['id']}),
            content_type='application/json',
        )
        self.assertEqual(reset_res.status_code, 200)
        self.assertEqual(reset_res.json()['deleted_count'], 1)
        self.assertEqual(reset_res.json()['category']['expected_amount'], 0.0)
        reset_cat = BudgetCategory.objects.get(category_id=cat['id'])
        self.assertEqual(float(reset_cat.expected_amount), 0.0)
        self.assertFalse(BudgetExpense.objects.filter(category__category_id=cat['id']).exists())

        # Verify Reset, header currency switcher, and in-page Add-to-Expense modal exist on Budget Tracker
        budget_html = self.client.get('/budget-tracker/').content.decode('utf-8')
        self.assertIn('id="kpi-currency-btn"', budget_html)
        self.assertIn('id="kpi-currency-menu"', budget_html)
        self.assertIn('id="kpi-expected-symbol"', budget_html)
        self.assertIn('id="kpi-current-symbol"', budget_html)
        self.assertIn('id="kpi-remaining-symbol"', budget_html)
        self.assertIn('promptResetCategory(', budget_html)
        self.assertIn('sendCategoryToExpense(', budget_html)
        self.assertIn('id="send-expense-modal"', budget_html)
        self.assertIn('id="expense-trackers-data"', budget_html)
        self.assertNotIn('/expense/?', budget_html)
        index_html = self.client.get('/').content.decode('utf-8')
        self.assertIn('Budget Tracking', index_html)
        self.assertIn('js-budget-kpi-symbol', index_html)
        self.assertIn('pos_budget_kpi_currency', index_html)
        self.assertIn('id="dashboard-budget-petal-chart"', index_html)
        self.assertIn('Utilities &amp; WiFi' if False else 'Utilities & WiFi', index_html.replace('\\u0026', '&'))
        expense_html = self.client.get('/expense/').content.decode('utf-8')
        self.assertIn('id="entry-tracker-select"', expense_html)
        self.assertIn("urlParams.get('new') === '1'", expense_html)

        # Delete category cascades its expenses cleanly
        del_cat_res = self.client.post(
            '/api/budget/category/delete/',
            data=json.dumps({'id': cat['id']}),
            content_type='application/json',
        )
        self.assertEqual(del_cat_res.status_code, 200)
        self.assertFalse(BudgetCategory.objects.filter(category_id=cat['id']).exists())
        self.assertFalse(BudgetExpense.objects.filter(expense_id=exp['id']).exists())

        # Verify Add-to-Expense checkbox toggles comma-separated items into Remarks and reduces category budget in DB
        self.assertIn('id="send-exp-include-items"', budget_html)
        self.assertIn('toggleSendExpItemsInRemarks()', budget_html)
        self.assertIn("sendExpCategoryItems.join(', ')", budget_html)
        self.assertIn('budget_category_id: sendExpCategoryId', budget_html)
        food_cat_res = self.client.post(
            '/api/budget/category/save/',
            data=json.dumps({'name': 'Food Test', 'expected_amount': 5000, 'currency': 'INR'}),
            content_type='application/json',
        )
        food_cat_id = food_cat_res.json()['category']['id']
        BudgetExpense.objects.create(
            expense_id='bexp_food_1',
            category_id=food_cat_id,
            title='Groceries',
            amount=1000,
            date='2027-01-01',
        )
        BudgetExpense.objects.create(
            expense_id='bexp_food_2',
            category_id=food_cat_id,
            title='Milk',
            amount=200,
            date='2027-01-01',
        )
        t_res = self.client.post(
            '/api/tracker/create/',
            data=json.dumps({'name': 'Personal Test', 'currency': 'INR'}),
            content_type='application/json',
        )
        tracker_id = t_res.json()['tracker_id']
        send_res = self.client.post(
            '/api/entry/save/',
            data=json.dumps({
                'tracker_id': tracker_id,
                'date': '2027-01-01',
                'type': 'expense',
                'description': 'Food Test',
                'amount': 1200,
                'remarks': 'Groceries, Milk',
                'budget_category_id': food_cat_id,
            }),
            content_type='application/json',
        )
        self.assertEqual(send_res.status_code, 200)
        self.assertEqual(send_res.json()['budget_category']['expected_amount'], 3800.0)
        self.assertEqual(float(BudgetCategory.objects.get(category_id=food_cat_id).expected_amount), 3800.0)
        self.assertFalse(BudgetExpense.objects.filter(category_id=food_cat_id).exists())
        saved_entry = Entry.objects.get(entry_id=send_res.json()['entry_id'])
        self.assertEqual(saved_entry.remarks, 'Groceries, Milk')
        # Income does not reduce category budget
        inc_res = self.client.post(
            '/api/entry/save/',
            data=json.dumps({
                'tracker_id': tracker_id,
                'date': '2027-01-01',
                'type': 'income',
                'description': 'Food Test',
                'amount': 500,
                'remarks': 'Refund',
                'budget_category_id': food_cat_id,
            }),
            content_type='application/json',
        )
        self.assertEqual(inc_res.status_code, 200)
        self.assertNotIn('budget_category', inc_res.json())
        self.assertEqual(float(BudgetCategory.objects.get(category_id=food_cat_id).expected_amount), 3800.0)
        # Deduction clamps at 0 instead of going negative
        over_res = self.client.post(
            '/api/entry/save/',
            data=json.dumps({
                'tracker_id': tracker_id,
                'date': '2027-01-01',
                'type': 'expense',
                'description': 'Food Test',
                'amount': 9000,
                'remarks': 'Catering',
                'budget_category_id': food_cat_id,
            }),
            content_type='application/json',
        )
        self.assertEqual(over_res.status_code, 200)
        self.assertEqual(over_res.json()['budget_category']['expected_amount'], 0.0)

    def test_settings_manage_consistency_data_delete_by_month(self):
        from tracker.models import Habit, HabitProgress

        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        Habit.objects.create(habit_id='h_test_1', title='Read', category='Learning', created_at='2026-11-01')
        HabitProgress.objects.create(habit_id='h_test_1', date='2026-11-05')
        HabitProgress.objects.create(habit_id='h_test_1', date='2026-11-18')
        HabitProgress.objects.create(habit_id='h_test_1', date='2026-12-03')

        settings_html = self.client.get('/settings/').content.decode('utf-8')
        self.assertIn('openConsistencyDataModal()', settings_html)
        self.assertIn('id="consistency-data-modal"', settings_html)
        self.assertIn('id="consistency-month-select"', settings_html)
        self.assertIn('id="consistency-year-select"', settings_html)
        self.assertIn('"2026-11": 2', settings_html)

        bad_res = self.client.post(
            '/api/settings/consistency/delete/',
            data=json.dumps({'month': 13, 'year': 2026}),
            content_type='application/json',
        )
        self.assertEqual(bad_res.status_code, 400)

        del_res = self.client.post(
            '/api/settings/consistency/delete/',
            data=json.dumps({'month': 11, 'year': 2026}),
            content_type='application/json',
        )
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(del_res.json()['deleted_count'], 2)
        self.assertFalse(HabitProgress.objects.filter(date__startswith='2026-11-').exists())
        self.assertTrue(HabitProgress.objects.filter(date='2026-12-03').exists())
        self.assertTrue(Habit.objects.filter(habit_id='h_test_1').exists())

    def test_tracker_currency_selection_and_persistence(self):
        from tracker.models import Tracker

        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        create_res = self.client.post(
            '/api/tracker/create/',
            data=json.dumps({'name': 'Dubai Trip', 'currency': 'AED'}),
            content_type='application/json',
        )
        self.assertEqual(create_res.status_code, 200)
        body = create_res.json()
        self.assertEqual(body['currency'], 'AED')
        t = Tracker.objects.get(tracker_id=body['tracker_id'])
        self.assertEqual(t.currency, 'AED')

        # Invalid currency defaults safely to INR
        fallback_res = self.client.post(
            '/api/tracker/create/',
            data=json.dumps({'name': 'Backup', 'currency': 'XYZ'}),
            content_type='application/json',
        )
        self.assertEqual(fallback_res.status_code, 200)
        self.assertEqual(fallback_res.json()['currency'], 'INR')

        expense_html = self.client.get('/expense/').content.decode('utf-8')
        self.assertIn('id="tracker-currency-options"', expense_html)
        for code in ('INR', 'USD', 'AED', 'EUR'):
            self.assertIn(f"selectNewTrackerCurrency('{code}')", expense_html)
        self.assertIn('"currency": "AED"', expense_html)

    def test_dashboard_todo_toggle_endpoint(self):
        from tracker.models import TodoTask

        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        t = TodoTask.objects.create(
            task_id='todo_dash_1',
            title='Review budget',
            completed=False,
            created_at=1700000000000,
            updated_at=1700000000000,
        )

        dash_html = self.client.get('/').content.decode('utf-8')
        self.assertIn('toggleDashboardTodo(this)', dash_html)
        self.assertIn('data-task-id="todo_dash_1"', dash_html)
        self.assertIn('id="dashboard-todo-progress-bar"', dash_html)

        res = self.client.post(
            '/api/todo/toggle/',
            data=json.dumps({'id': 'todo_dash_1', 'completed': True}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body['completed'])
        self.assertEqual(body['completed_todos'], 1)
        self.assertEqual(body['total_todos'], 1)
        self.assertEqual(body['todo_progress'], 100)
        t.refresh_from_db()
        self.assertTrue(t.completed)

        # Toggle back to incomplete
        res2 = self.client.post(
            '/api/todo/toggle/',
            data=json.dumps({'id': 'todo_dash_1', 'completed': False}),
            content_type='application/json',
        )
        self.assertEqual(res2.status_code, 200)
        self.assertFalse(res2.json()['completed'])
        self.assertEqual(res2.json()['todo_progress'], 0)

    def test_job_tracker_accessible_without_login(self):
        # Ensure logged-out client can access /job-tracker/ and its APIs directly
        guest_res = self.client.get('/job-tracker/')
        self.assertEqual(guest_res.status_code, 200)
        guest_html = guest_res.content.decode('utf-8')
        self.assertIn('id="section-all-jobs"', guest_html)
        self.assertIn('Guest Viewer', guest_html)
        self.assertIn('href="/login/"', guest_html)
        self.assertNotIn('openLogoutFromMenu()', guest_html)

        # Guest can add a job location via API without redirecting to login
        loc_res = self.client.post(
            '/api/jobs/location/add/',
            data=json.dumps({'name': 'PublicTestCity'}),
            content_type='application/json',
        )
        self.assertEqual(loc_res.status_code, 200)

        # Other protected pages still redirect logged-out users to /login/
        for protected in ['/', '/expense/', '/budget-tracker/', '/settings/', '/notes/', '/diary/', '/todo/', '/task/', '/reminder/', '/money-check/']:
            r = self.client.get(protected)
            self.assertEqual(r.status_code, 302)
            self.assertTrue(r['Location'].startswith('/login/'))

        # Logged-in user still sees full Job Tracker + Settings/Logout
        session = self.client.session
        session['is_logged_in'] = True
        session.save()
        auth_res = self.client.get('/job-tracker/')
        self.assertEqual(auth_res.status_code, 200)
        auth_html = auth_res.content.decode('utf-8')
        self.assertIn('Admin User', auth_html)
        self.assertIn('openLogoutFromMenu()', auth_html)

    def test_all_delete_flows_persist_in_db_and_never_reseed(self):
        from tracker.models import (
            Tracker, Entry, Note, DiaryEntry, TodoTask, Reminder,
            HabitCategory, Habit, HabitProgress, MoneyCheckRecord,
            JobLocation, JobOpportunity,
        )

        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        # 1. Notes: initial seed -> delete all -> reload stays empty
        self.assertEqual(self.client.get('/notes/').status_code, 200)
        self.assertTrue(Note.objects.exists())
        res = self.client.post('/api/save_notes/', data='[]', content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Note.objects.count(), 0)
        self.client.get('/notes/')
        self.assertEqual(Note.objects.count(), 0)

        # 2. Diary: initial seed -> delete all -> reload stays empty
        self.assertEqual(self.client.get('/diary/').status_code, 200)
        self.assertTrue(DiaryEntry.objects.exists())
        res = self.client.post('/api/save_diary/', data='{}', content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(DiaryEntry.objects.count(), 0)
        self.client.get('/diary/')
        self.assertEqual(DiaryEntry.objects.count(), 0)

        # 3. Todos: initial seed -> delete all -> reload stays empty
        self.assertEqual(self.client.get('/todo/').status_code, 200)
        self.assertTrue(TodoTask.objects.exists())
        res = self.client.post('/api/save_todos/', data='[]', content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(TodoTask.objects.count(), 0)
        self.client.get('/todo/')
        self.assertEqual(TodoTask.objects.count(), 0)

        # 4. Reminders: initial seed -> delete all -> reload stays empty
        self.assertEqual(self.client.get('/reminder/').status_code, 200)
        self.assertTrue(Reminder.objects.exists())
        res = self.client.post('/api/save_reminders/', data='[]', content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.assertEqual(Reminder.objects.count(), 0)
        self.client.get('/reminder/')
        self.assertEqual(Reminder.objects.count(), 0)

        # 5. Consistency tracker: duplicate history safe + delete all stays empty
        self.assertEqual(self.client.get('/task/').status_code, 200)
        self.assertTrue(Habit.objects.exists())
        dup_payload = {
            'categories': [{'id': 'c1', 'name': 'Focus', 'color': 'blue'}],
            'tasks': [{'id': 'h1', 'title': 'Deep Work', 'category': 'Focus', 'createdAt': '2026-12-01'}],
            'history': {'2026-12-01': ['h1', 'h1']},
        }
        res_dup = self.client.post('/api/save_task_state/', data=json.dumps(dup_payload), content_type='application/json')
        self.assertEqual(res_dup.status_code, 200)
        self.assertEqual(HabitProgress.objects.count(), 1)
        res_empty = self.client.post(
            '/api/save_task_state/',
            data=json.dumps({'categories': [], 'tasks': [], 'history': {}}),
            content_type='application/json',
        )
        self.assertEqual(res_empty.status_code, 200)
        self.assertEqual(HabitCategory.objects.count(), 0)
        self.assertEqual(Habit.objects.count(), 0)
        self.assertEqual(HabitProgress.objects.count(), 0)
        self.client.get('/task/')
        self.assertEqual(HabitCategory.objects.count(), 0)
        self.assertEqual(Habit.objects.count(), 0)

        # 6. Money Check: add then delete all from DB
        add_mc = self.client.post(
            '/api/save_money_records/',
            data=json.dumps([{'id': 'mc_1', 'type': 'give', 'name': 'Alex', 'amount': 500, 'date': '2026-12-25', 'completed': False}]),
            content_type='application/json',
        )
        self.assertEqual(add_mc.status_code, 200)
        self.assertEqual(MoneyCheckRecord.objects.count(), 1)
        del_mc = self.client.post('/api/save_money_records/', data='[]', content_type='application/json')
        self.assertEqual(del_mc.status_code, 200)
        self.assertEqual(MoneyCheckRecord.objects.count(), 0)

        # 7. Job Locations: delete all -> reload stays empty
        self.assertEqual(self.client.get('/job-tracker/').status_code, 200)
        for loc in list(JobLocation.objects.all()):
            r = self.client.post('/api/jobs/location/delete/', data=json.dumps({'id': loc.id}), content_type='application/json')
            self.assertEqual(r.status_code, 200)
        self.assertEqual(JobLocation.objects.count(), 0)
        self.assertEqual(JobOpportunity.objects.count(), 0)
        self.client.get('/job-tracker/')
        self.assertEqual(JobLocation.objects.count(), 0)

        # 8. Expense Tracker & Entry delete returns 404 when missing and cascades cleanly
        t_res = self.client.post('/api/tracker/create/', data=json.dumps({'name': 'Temp', 'currency': 'USD'}), content_type='application/json')
        tid = t_res.json()['tracker_id']
        e_res = self.client.post(
            '/api/entry/save/',
            data=json.dumps({'tracker_id': tid, 'date': '2026-12-25', 'type': 'expense', 'description': 'Coffee', 'amount': 5}),
            content_type='application/json',
        )
        eid = e_res.json()['entry_id']
        self.assertEqual(Entry.objects.filter(entry_id=eid).count(), 1)
        self.assertEqual(
            self.client.post('/api/entry/delete/', data=json.dumps({'entry_id': 'missing_id'}), content_type='application/json').status_code,
            404,
        )
        self.assertEqual(
            self.client.post('/api/entry/delete/', data=json.dumps({'entry_id': eid}), content_type='application/json').status_code,
            200,
        )
        self.assertFalse(Entry.objects.filter(entry_id=eid).exists())
        # Re-add entry then delete tracker -> cascades entry
        e2_res = self.client.post(
            '/api/entry/save/',
            data=json.dumps({'tracker_id': tid, 'date': '2026-12-25', 'type': 'expense', 'description': 'Lunch', 'amount': 12}),
            content_type='application/json',
        )
        eid2 = e2_res.json()['entry_id']
        self.assertEqual(
            self.client.post('/api/tracker/delete/', data=json.dumps({'tracker_id': 'missing_t'}), content_type='application/json').status_code,
            404,
        )
        self.assertEqual(
            self.client.post('/api/tracker/delete/', data=json.dumps({'tracker_id': tid}), content_type='application/json').status_code,
            200,
        )
        self.assertFalse(Tracker.objects.filter(tracker_id=tid).exists())
        self.assertFalse(Entry.objects.filter(entry_id=eid2).exists())

        # 9. Non-numeric Note ID does not crash /notes/
        Note.objects.create(note_id='note_alpha', title='Alpha', content='Body', created_at=100, updated_at=100)
        self.assertEqual(self.client.get('/notes/').status_code, 200)

    def test_job_form_allows_all_optional_fields(self):
        from tracker.models import JobOpportunity

        jt_html = self.client.get('/job-tracker/').content.decode('utf-8')
        for field_id in ('job-title', 'job-company', 'job-experience', 'job-salary', 'job-place', 'job-location-select', 'job-link', 'job-description'):
            marker = f'id="{field_id}"'
            self.assertIn(marker, jt_html)
            snippet = jt_html.split(marker, 1)[1].split('>', 1)[0]
            self.assertNotIn('required', snippet, msg=f'{field_id} should not be required')

        # Both tables replace the Location column with Place
        self.assertEqual(jt_html.count('<th class="py-3.5 px-5">Place</th>'), 2)
        self.assertNotIn('<th class="py-3.5 px-5">Location</th>', jt_html)

        # Save a completely empty job payload and another partial payload (no false duplicate block)
        r1 = self.client.post('/api/jobs/save/', data=json.dumps({}), content_type='application/json')
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()['job']['location'], '')
        self.assertEqual(r1.json()['job']['place'], '')
        self.assertIsNone(r1.json()['job']['location_id'])

        r2 = self.client.post('/api/jobs/save/', data=json.dumps({'title': 'Quick Lead', 'place': 'Infopark Kochi'}), content_type='application/json')
        self.assertEqual(r2.status_code, 200)
        self.assertEqual(r2.json()['job']['title'], 'Quick Lead')
        self.assertEqual(r2.json()['job']['place'], 'Infopark Kochi')
        self.assertEqual(JobOpportunity.objects.count(), 2)

        # Page still renders cleanly with blank/partial job entries and place
        reload_html = self.client.get('/job-tracker/').content.decode('utf-8')
        self.assertIn('Quick Lead', reload_html)
        self.assertIn('Infopark Kochi', reload_html)

    def test_timeline_crud_and_db_persistence(self):
        from tracker.models import TimelineEntry

        # Logged-out users redirect to login
        self.assertEqual(self.client.get('/timeline/').status_code, 302)

        session = self.client.session
        session['is_logged_in'] = True
        session.save()

        # Empty by default (no sample data), no stats cards, all fields optional, no "(Optional)" label text
        page_html = self.client.get('/timeline/').content.decode('utf-8')
        self.assertEqual(TimelineEntry.objects.count(), 0)
        self.assertIn('id="tl-canvas"', page_html)
        self.assertNotIn('id="tl-stat-total"', page_html)
        self.assertNotIn('id="tl-stat-years"', page_html)
        self.assertNotIn('id="tl-stat-latest"', page_html)
        self.assertNotIn('(Optional)', page_html)
        for field_id in ('tl-date-input', 'tl-tag-input', 'tl-title-input', 'tl-content-input'):
            snippet = page_html.split(f'id="{field_id}"', 1)[1].split('>', 1)[0]
            self.assertNotIn('required', snippet, msg=f'{field_id} should not be required')
        self.assertIn('href="/timeline/"', self.client.get('/').content.decode('utf-8'))

        # Invalid date format still rejected, empty fields allowed
        self.assertEqual(
            self.client.post('/api/timeline/save/', data=json.dumps({'date': 'not-a-date'}), content_type='application/json').status_code,
            400,
        )
        blank_res = self.client.post('/api/timeline/save/', data=json.dumps({}), content_type='application/json')
        self.assertEqual(blank_res.status_code, 200)
        blank_id = blank_res.json()['entry']['id']
        self.assertEqual(blank_res.json()['entry']['date'], '')
        self.client.post('/api/timeline/delete/', data=json.dumps({'id': blank_id}), content_type='application/json')

        # Create entry
        create_res = self.client.post(
            '/api/timeline/save/',
            data=json.dumps({'date': '2026-12-28', 'title': 'Launched v2', 'tag': 'Milestone', 'content': 'Shipped the new vertical timeline.'}),
            content_type='application/json',
        )
        self.assertEqual(create_res.status_code, 200)
        entry_id = create_res.json()['entry']['id']
        self.assertEqual(TimelineEntry.objects.count(), 1)

        # Edit entry
        edit_res = self.client.post(
            '/api/timeline/save/',
            data=json.dumps({'id': entry_id, 'date': '2026-12-27', 'title': 'Launched v2.1', 'tag': 'Career', 'content': 'Updated story text.'}),
            content_type='application/json',
        )
        self.assertEqual(edit_res.status_code, 200)
        self.assertEqual(edit_res.json()['entry']['title'], 'Launched v2.1')

        reloaded = self.client.get('/timeline/').content.decode('utf-8')
        self.assertIn('Launched v2.1', reloaded)
        self.assertIn('Updated story text.', reloaded)

        # Delete missing returns 404; delete real removes from DB and stays empty
        self.assertEqual(
            self.client.post('/api/timeline/delete/', data=json.dumps({'id': 'tl_missing'}), content_type='application/json').status_code,
            404,
        )
        del_res = self.client.post(
            '/api/timeline/delete/',
            data=json.dumps({'id': entry_id}),
            content_type='application/json',
        )
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(TimelineEntry.objects.count(), 0)
        self.assertNotIn('Launched v2.1', self.client.get('/timeline/').content.decode('utf-8'))
