"""ESS Team Desk test run (Lab Worksheet 11). Usage: python docs/testing/run_tests.py <app_dir> <label>
Example: python docs/testing/run_tests.py . run2   (needs Flask; optional: coverage run --branch)
Expected results are written into each check before execution."""
import sys, os, shutil, tempfile, re, datetime as dt, json, glob
SRC = os.path.abspath(sys.argv[1]); LABEL = sys.argv[2]; HERE = os.path.dirname(os.path.abspath(__file__))
work = tempfile.mkdtemp(); shutil.copytree(SRC, work, dirs_exist_ok=True, ignore=shutil.ignore_patterns('.git','schedule.db','secret.key','backups','__pycache__'))
sys.path.insert(0, work); os.chdir(work)
import app as A
A.app.config['TESTING'] = False
results = {}
def check(tc, cond, note): results.setdefault(tc, []).append((bool(cond), note))
def client(): return A.app.test_client()
def login(c,u,p): return c.post('/login', data={'username':u,'password':p}, follow_redirects=True)
def q(sql, args=()):
    with A.app.app_context(): return A.get_db().execute(sql, args).fetchall()
today = dt.date(2026,12,1)  # fixed dates used for data; Tuesday
mon = dt.date(2026,11,30)
adm = client(); login(adm,'admin','admin123')
def add(name,pos,team,user,pw='password1',status='Active'):
    return adm.post('/employees/add', data={'full_name':name,'position':pos,'team_type':team,'contact':'','status':status,'username':user,'password':pw}, follow_redirects=True)
# ---------- TC-01 dtr_hours (unit, BVA + branch)
check('TC-01', A.dtr_hours('08:00','17:00')==9.0, 'day shift 9.0h')
check('TC-01', A.dtr_hours('22:00','06:00')==8.0, 'overnight branch 8.0h')
check('TC-01', A.dtr_hours('08:00','08:01')==0.02, 'one-minute boundary 0.02h')
check('TC-01', A.dtr_hours(None,'10:00')==0.0, 'missing time-in returns 0.0 (exception branch)')
# ---------- TC-02 valid_date (unit, EP)
check('TC-02', A.valid_date('2026-12-01') is True, 'ISO date valid')
check('TC-02', A.valid_date('2026-02-30') is False, 'impossible date invalid')
check('TC-02', A.valid_date('12/01/2026') is False, 'wrong format invalid')
check('TC-02', A.valid_date(None) is False, 'None invalid')
# ---------- TC-03 set_shift_times (unit, EP)
check('TC-03', A.set_shift_times('Rest Day','06:00','10:00')==(None,None), 'Rest Day clears times')
check('TC-03', A.set_shift_times('Morning','','')==('06:00','14:00'), 'blank times use Morning preset')
check('TC-03', A.set_shift_times('Closing','','')==('16:00','00:00'), 'Closing preset 16:00-00:00')
try: A.set_shift_times('Morning','25:00','10:00'); ok=False
except ValueError: ok=True
check('TC-03', ok, 'invalid hour raises ValueError')
# ---------- TC-06 add employee validation (integration, BVA)
r = add('Seven Pw','Cook','Internal','sevenpw','1234567'); check('TC-06', b'at least 8 characters' in r.data and not q("SELECT 1 FROM employees WHERE username='sevenpw'"), '7-char password rejected')
r = add('Ana Cruz','Cook','Internal','ana','12345678'); check('TC-06', b'sign-in created' in r.data, '8-char password accepted')
r = add('Ana Two','Cook','Internal','ana','12345678'); check('TC-06', b'already in use' in r.data, 'duplicate username rejected')
r = adm.post('/employees/add', data={'full_name':'No Team','position':'Cook','team_type':'','username':'noteam','password':'12345678'}, follow_redirects=True); check('TC-06', b'choose Internal or External' in r.data, 'missing team type rejected')
add('Ben Diaz','Service Crew','External','ben'); add('Cora Uy','Dining Crew','External','cora'); add('Dan Inactive','Cook','Internal','dan',status='Inactive')
ids = {r['username']:r['id'] for r in q("SELECT id,username FROM employees")}
# ---------- TC-05 sign-in roles (integration, EP)
c = client(); r = login(c,'admin','admin123'); check('TC-05', b'Good day, admin' in r.data, 'admin lands on Overview')
c = client(); r = login(c,'ana','12345678'); check('TC-05', b'Hello, Ana' in r.data, 'active employee lands on My workspace')
r = c.get('/dashboard', follow_redirects=True); check('TC-05', b"You don&#39;t have access to that page." in r.data, 'employee blocked from admin page')
c = client(); r = login(c,'ana','wrongpass'); check('TC-05', b'Invalid username or password.' in r.data, 'wrong password rejected')
c = client(); r = login(c,'dan','password1'); check('TC-05', b'Invalid username or password.' in r.data, 'inactive employee rejected')
c = client(); r = c.get('/schedules', follow_redirects=True); check('TC-05', b'Please sign in to continue.' in r.data, 'anonymous user redirected to sign in')
# ---------- TC-04 shift duration boundary (unit/BVA through route)
r = adm.post('/schedules/save', data={'employee_id':ids['ana'],'schedule_date':'2026-12-14','shift_type':'Morning','start_time':'06:00','end_time':'18:00'}, follow_redirects=True); check('TC-04', b'Shift added' in r.data, '12h shift accepted')
r = adm.post('/schedules/save', data={'employee_id':ids['ben'],'schedule_date':'2026-12-14','shift_type':'Morning','start_time':'06:00','end_time':'18:01'}, follow_redirects=True); check('TC-04', b'12 hours or less' in r.data, '12h01m shift rejected')
# ---------- TC-07 one shift per employee per day
r = adm.post('/schedules/save', data={'employee_id':ids['ana'],'schedule_date':'2026-12-14','shift_type':'Afternoon'}, follow_redirects=True); check('TC-07', b'already has a shift that day' in r.data, 'second shift same day rejected')
r = adm.post('/schedules/save', data={'employee_id':ids['dan'],'schedule_date':'2026-12-15','shift_type':'Morning'}, follow_redirects=True); check('TC-07', b'Choose an active employee.' in r.data, 'inactive employee cannot be scheduled')
# ---------- TC-08 auto-rotate (integration, white-box paths)
adm.post('/schedules/save', data={'employee_id':ids['ana'],'schedule_date':'2026-11-30','shift_type':'Closing'})
for i in range(7):
    adm.post('/schedules/save', data={'employee_id':ids['cora'],'schedule_date':(mon+dt.timedelta(days=i)).isoformat(),'shift_type':'Morning'})
r = adm.post('/schedules/auto-rotate', data={'week':'2026-12-02'}, follow_redirects=True)
week = lambda u: q("SELECT schedule_date,shift_type,notes FROM schedules WHERE employee_id=? AND schedule_date BETWEEN '2026-11-30' AND '2026-12-06'", (ids[u],))
a, b_, cc = week('ana'), week('ben'), week('cora')
check('TC-08', len(a)==7 and len(b_)==7, 'blank employee-days filled to 7 entries')
check('TC-08', sum(x['shift_type']=='Rest Day' for x in a)==1 and sum(x['shift_type']=='Rest Day' for x in b_)==1, 'exactly one rest day each')
check('TC-08', any(x['schedule_date']=='2026-11-30' and x['shift_type']=='Closing' and x['notes']=='' for x in a), 'manager-entered Monday Closing preserved')
check('TC-08', b'Cora Uy' in r.data and b'without a rest day' in r.data and len(cc)==7, 'fully-booked employee reported as conflict, not overwritten')
check('TC-08', not q("SELECT 1 FROM schedules WHERE employee_id=? AND schedule_date BETWEEN '2026-11-30' AND '2026-12-06'", (ids['dan'],)), 'inactive employee not rotated')
# ---------- TC-09 daily DTR batch (integration, decision table)
day='2026-12-01'
roster = {r['id'] for r in q("SELECT e.id FROM schedules s JOIN employees e ON e.id=s.employee_id WHERE s.schedule_date=? AND s.shift_type NOT IN ('Rest Day','Approved Leave')",(day,))}
data={'work_date':day}
for i in roster: data[f'time_in_{i}']='05:55'; data[f'time_out_{i}']='14:02'
r = adm.post('/dtr/batch-save', data=data, follow_redirects=True)
check('TC-09', f'DTR records saved for {len(roster)} scheduled members'.encode() in r.data and len(q("SELECT 1 FROM dtr_entries WHERE work_date=?", (day,)))==len(roster), 'all scheduled members saved')
bad = dict(data); k = next(iter(roster)); bad[f'time_in_{k}']='09:00'; bad[f'time_out_{k}']='09:00'
for i in roster:
    if i!=k: bad[f'time_in_{i}']='06:30'
r = adm.post('/dtr/batch-save', data=bad, follow_redirects=True)
check('TC-09', b'cannot be the same' in r.data and not q("SELECT 1 FROM dtr_entries WHERE work_date=? AND time_in='06:30'",(day,)), 'same IN/OUT rejects whole batch (rolled back)')
rest = [r['employee_id'] for r in q("SELECT employee_id FROM schedules WHERE schedule_date=? AND shift_type='Rest Day'",(day,))]
check('TC-09', all(x not in roster for x in rest), 'rest-day members excluded from roster')
# ---------- TC-10 manual entry, duplicate, correction, filter
r = adm.post('/dtr', data={'employee_id':k,'work_date':day,'time_in':'06:00','time_out':'14:00'}, follow_redirects=True); check('TC-10', b'already exists' in r.data, 'duplicate DTR date rejected')
r = adm.post('/dtr', data={'employee_id':ids['ana'],'work_date':'2026-11-20','time_in':'22:00','time_out':'06:30','notes':'logbook p.12'}, follow_redirects=True); check('TC-10', b'transcribed from the physical logbook' in r.data, 'one-off entry saved with logbook source')
eid = q("SELECT id FROM dtr_entries WHERE employee_id=? AND work_date='2026-11-20'",(ids['ana'],))[0]['id']
r = adm.post(f'/dtr/{eid}/edit', data={'employee_id':ids['ana'],'work_date':'2026-11-20','time_in':'22:00','time_out':'06:00','notes':'corrected'}, follow_redirects=True); check('TC-10', b'DTR correction saved' in r.data and q("SELECT time_out FROM dtr_entries WHERE id=?",(eid,))[0][0]=='06:00', 'correction saved')
r = adm.get(f'/dtr?employee_id={ids["ana"]}&from_date=2026-11-20&to_date=2026-11-20'); check('TC-10', b'8.00 elapsed hours' in r.data, 'filter shows overnight total 8.00 h')
src = q("SELECT source FROM dtr_entries WHERE id=?",(eid,))[0][0]; check('TC-10', src=='Physical logbook (transcribed by Admin)', 'source recorded as physical logbook')
# ---------- TC-11 leave approval
ec = client(); login(ec,'ben','password1')
r = ec.post('/my', data={'request_type':'Leave','start_date':'2026-12-03','end_date':'2026-12-04','reason':'Family event'}, follow_redirects=True); check('TC-11', b'Request submitted' in r.data, 'leave submitted')
rid = q("SELECT id FROM requests WHERE employee_id=? AND request_type='Leave'",(ids['ben'],))[0][0]
r = adm.post(f'/requests/{rid}/decision', data={'status':'Approved','admin_note':'ok'}, follow_redirects=True); check('TC-11', b'Leave approved' in r.data, 'leave approved message')
rows = q("SELECT shift_type,start_time FROM schedules WHERE employee_id=? AND schedule_date IN ('2026-12-03','2026-12-04')",(ids['ben'],))
check('TC-11', len(rows)==2 and all(x['shift_type']=='Approved Leave' and x['start_time'] is None for x in rows), 'both dates become Approved Leave')
r = adm.get('/dtr?day=2026-12-03'); form = r.data.split(b'id="daily-dtr-form"')[1].split(b'</form>')[0] if b'id="daily-dtr-form"' in r.data else b''
check('TC-11', b'Ben Diaz' not in form, 'on-leave employee excluded from DTR roster')
r = ec.post('/my', data={'request_type':'Leave','start_date':'2026-12-05','end_date':'2026-12-04','reason':'x'}, follow_redirects=True); check('TC-11', b'valid dates' in r.data, 'end before start rejected')
# ---------- TC-12 shift change + withdraw + double decision
r = ec.post('/my', data={'request_type':'Shift change','start_date':'2026-12-05','end_date':'2026-12-05','reason':'class'}, follow_redirects=True); check('TC-12', b'valid dates' in r.data, 'shift change without requested shift rejected')
ec.post('/my', data={'request_type':'Shift change','start_date':'2026-12-05','end_date':'2026-12-05','requested_shift':'Closing','reason':'class'})
sid = q("SELECT id FROM requests WHERE request_type='Shift change'")[0][0]
r = adm.post(f'/requests/{sid}/decision', data={'status':'Approved'}, follow_redirects=True)
row = q("SELECT shift_type,start_time,end_time FROM schedules WHERE employee_id=? AND schedule_date='2026-12-05'",(ids['ben'],))[0]
check('TC-12', tuple(row)==('Closing','16:00','00:00'), 'approved shift change applies Closing 16:00-00:00')
r = adm.post(f'/requests/{sid}/decision', data={'status':'Declined'}, follow_redirects=True); check('TC-12', b'already reviewed' in r.data, 'second decision blocked')
ec.post('/my', data={'request_type':'Leave','start_date':'2026-12-20','end_date':'2026-12-20','reason':'x'})
wid = q("SELECT id FROM requests WHERE start_date='2026-12-20'")[0][0]
other = client(); login(other,'ana','12345678'); r = other.post(f'/my/requests/{wid}/withdraw', follow_redirects=True); check('TC-12', b'Only your own pending requests' in r.data, 'other employee cannot withdraw')
r = ec.post(f'/my/requests/{wid}/withdraw', follow_redirects=True); check('TC-12', b'withdrawn' in r.data and not q("SELECT 1 FROM requests WHERE id=?",(wid,)), 'owner withdraws pending request')
# ---------- TC-13 monthly report
adm.post('/dtr', data={'employee_id':ids['ana'],'work_date':'2026-10-31','time_in':'06:00','time_out':'14:00'})
r = adm.get(f'/employees/{ids["ana"]}/dtr?month=2026-11')
check('TC-13', b'2026-11-20' in r.data and b'2026-10-31' not in r.data, 'only selected month listed')
nov = q("SELECT time_in,time_out FROM dtr_entries WHERE employee_id=? AND work_date LIKE '2026-11-%'",(ids['ana'],)); tot = round(sum(A.dtr_hours(x[0],x[1]) for x in nov),2)
check('TC-13', f'{tot:.2f} elapsed hours'.encode() in r.data, f'monthly total {tot:.2f} h shown')
r = adm.get(f'/employees/{ids["ana"]}/dtr?month=bad', follow_redirects=True); check('TC-13', b'Invalid month' in r.data, 'invalid month falls back with warning')
# ---------- TC-14 weekly backup
p, created = A.create_weekly_backup(); y,w,_ = dt.datetime.now().isocalendar()
check('TC-14', created and os.path.basename(p)==f'schedule-{y}-W{w:02d}.sqlite3', 'backup named by ISO year/week')
p2, created2 = A.create_weekly_backup(); check('TC-14', not created2, 'second run same week skipped')
os.remove(p)
for i in range(1,15): open(os.path.join(A.BACKUP_DIR, f'schedule-2020-W{i:02d}.sqlite3'),'w').close()
A.create_weekly_backup(); check('TC-14', len(glob.glob(os.path.join(A.BACKUP_DIR,'schedule-*.sqlite3')))==12, 'only 12 most recent backups kept')
# ---------- TC-15 Overview hours for custom shift (acceptance)
add('Eve Lim','Cook','Internal','eve'); eve = q("SELECT id FROM employees WHERE username='eve'")[0][0]
r = adm.post('/schedules/save', data={'employee_id':eve,'schedule_date':dt.date.today().isoformat(),'shift_type':'Morning','start_time':'06:00','end_time':'10:00'}, follow_redirects=True)
check('TC-15', b'Shift added' in r.data, 'custom 06:00-10:00 shift saved for a member with no shift today')
r = adm.get('/dashboard'); row = r.data.split(b'Eve Lim')[1].split(b'</tr>')[0] if b'Eve Lim' in r.data else b''; m = re.findall(rb'<td>([^<]*hrs)</td>', row)
check('TC-15', b'4 hrs' in m or b'4.0 hrs' in m, f'Overview shows 4 hrs for 06:00-10:00 (actual: {[x.decode() for x in m]})')
# ---------- TC-16 saving roster with no times entered
d2='2026-12-02'; before = len(q("SELECT 1 FROM dtr_entries WHERE work_date=?",(d2,)))
r = adm.post('/dtr/batch-save', data={'work_date':d2}, follow_redirects=True)
after = len(q("SELECT 1 FROM dtr_entries WHERE work_date=?",(d2,)))
check('TC-16', after==before, f'no empty DTR records created when nothing was entered (created {after-before})')
# ---------- TC-17 employee portal partial record display
adm.post('/dtr/batch-save', data={'work_date':'2026-12-02', f'time_in_{ids["ana"]}':'13:55'})
pc = client(); r = login(pc,'ana','12345678')
check('TC-17', b'<td>None</td>' not in r.data, 'missing time shown as a dash, not "None"')
# ---------- TC-18 edit employee with blank name
r = adm.post(f'/employees/{ids["cora"]}/edit', data={'full_name':'','position':'','team_type':'External','status':'Active','username':'cora','password':''}, follow_redirects=True)
check('TC-18', b'updated' not in r.data, 'blank name/position rejected')
r = adm.get('/schedules?week=2026-11-30'); check('TC-18', r.status_code==200, f'weekly schedule still loads (HTTP {r.status_code})')
# ---------- TC-19 Windows build inputs present (static inspection)
bat = open(os.path.join(SRC,'build_windows.bat')).read()
check('TC-19', 'desktop_launcher.py' in bat and os.path.exists(os.path.join(SRC,'desktop_launcher.py')), 'build_windows.bat entry script desktop_launcher.py exists in repository')
# ---------- report
out = {tc: {'pass': all(x[0] for x in v), 'checks': v} for tc,v in sorted(results.items(), key=lambda kv:int(kv[0][3:]))}
for tc,v in out.items():
    print(f"{tc}: {'PASS' if v['pass'] else 'FAIL'}")
    for okk,n in v['checks']: print(f"    [{'ok' if okk else 'XX'}] {n}")
print(f"{LABEL}: {sum(v['pass'] for v in out.values())}/{len(out)} passed")
json.dump(out, open(os.path.join(HERE, f'results_{LABEL}.json'),'w'), indent=1)
