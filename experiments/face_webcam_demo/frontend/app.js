const state = {
  view: 'dashboard', stream: null, cameraKind: null, previewTimer: null, previewBusy: false,
  fps: 2, recognitionToken: null, selectedEmployeeId: null, enrolling: false, cameraRequest: 0,
};
const $ = id => document.getElementById(id);
const viewNames = {
  dashboard: 'Tổng quan', kiosk: 'Face Kiosk', register: 'Đăng ký nhân viên',
  employees: 'Danh sách nhân viên', attendance: 'Lịch sử chấm công', settings: 'Cài đặt',
};

function escapeHtml(value) {
  return String(value ?? '').replace(/[&<>"']/g, char => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[char]);
}
function message(id, text, type = '') {
  const element = $(id);
  element.textContent = text;
  element.className = 'message' + (type ? ' ' + type : '');
}
async function api(path, options = {}) {
  const response = await fetch(path, {
    ...options,
    headers: { 'Content-Type': 'application/json', ...(options.headers || {}) },
  });
  let body;
  try { body = await response.json(); } catch { body = {}; }
  if (!response.ok) {
    const detail = body.detail;
    throw new Error(typeof detail === 'string' ? detail : 'Yêu cầu thất bại (' + response.status + ').');
  }
  return body;
}
const post = (path, value) => api(path, { method: 'POST', body: JSON.stringify(value) });
const patch = (path, value) => api(path, { method: 'PATCH', body: JSON.stringify(value) });
const shortTime = value => value ? new Date(value).toLocaleTimeString('vi-VN', { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '—';
const shortDate = value => value ? value.split('-').reverse().join('/') : '—';

async function showView(view) {
  if (!viewNames[view]) return;
  stopCamera();
  state.view = view;
  document.querySelectorAll('.view').forEach(element => element.classList.toggle('active', element.id === 'view-' + view));
  document.querySelectorAll('.nav-item').forEach(element => element.classList.toggle('active', element.dataset.view === view));
  $('pageTitle').textContent = viewNames[view];
  if (view === 'dashboard') await loadDashboard();
  if (view === 'employees') await loadEmployees();
  if (view === 'attendance') await loadAttendance();
  if (view === 'settings') await loadSettings();
}
document.querySelectorAll('[data-view]').forEach(button => button.addEventListener('click', () => showView(button.dataset.view)));

function table(headers, rows, empty) {
  if (!rows.length) return `<div class="empty-table">${escapeHtml(empty)}</div>`;
  return `<table class="table"><thead><tr>${headers.map(head => `<th>${escapeHtml(head)}</th>`).join('')}</tr></thead><tbody>${rows.join('')}</tbody></table>`;
}

async function loadDashboard() {
  try {
    const data = await api('/api/dashboard');
    $('todayLabel').textContent = shortDate(data.today);
    $('statEmployees').textContent = data.employees;
    $('statIn').textContent = data.check_ins;
    $('statOut').textContent = data.check_outs;
    $('statFailed').textContent = data.failed_recognitions;
    $('recentTable').innerHTML = table(
      ['Nhân viên', 'Ngày', 'Giờ vào', 'Giờ ra', 'Trạng thái'],
      data.recent.map(row => `<tr><td><strong>${escapeHtml(row.full_name)}</strong><small>${escapeHtml(row.employee_code)}</small></td><td>${shortDate(row.work_date)}</td><td>${shortTime(row.check_in)}</td><td>${shortTime(row.check_out)}</td><td><span class="badge ${row.check_out ? '' : 'warn'}">${row.check_out ? 'Hoàn tất' : 'Đã vào'}</span></td></tr>`),
      'Chưa có lượt chấm công nào. Mở Face Kiosk để bắt đầu.'
    );
  } catch (error) { $('recentTable').innerHTML = `<div class="empty-table">${escapeHtml(error.message)}</div>`; }
}

async function loadEmployees() {
  try {
    const rows = await api('/api/employees');
    $('employeesTable').innerHTML = table(
      ['Nhân viên', 'Phòng ban / Chức vụ', 'Khuôn mặt', 'Trạng thái', 'Thao tác'],
      rows.map(row => `<tr><td><strong>${escapeHtml(row.full_name)}</strong><small>${escapeHtml(row.employee_code)}</small></td><td>${escapeHtml(row.department)}<small>${escapeHtml(row.position)}</small></td><td><span class="badge ${row.has_face ? '' : 'muted'}">${row.has_face ? 'Đã đăng ký' : 'Chưa đăng ký'}</span><small>${row.face_registered_at ? shortDate(row.face_registered_at.slice(0, 10)) : ''}</small></td><td><span class="badge ${row.is_active ? '' : 'muted'}">${row.is_active ? 'Hoạt động' : 'Vô hiệu'}</span></td><td><div class="table-actions"><button class="mini" data-employee-action="detail" data-id="${row.id}">Chi tiết</button><button class="mini" data-employee-action="reenroll" data-id="${row.id}">Đăng ký lại</button>${row.has_face ? `<button class="mini danger" data-employee-action="delete-face" data-id="${row.id}">Xóa khuôn mặt</button>` : ''}<button class="mini ${row.is_active ? 'danger' : ''}" data-employee-action="toggle" data-id="${row.id}">${row.is_active ? 'Vô hiệu hóa' : 'Kích hoạt'}</button></div></td></tr>`),
      'Chưa có nhân viên. Hãy tạo hồ sơ trong mục Đăng ký nhân viên.'
    );
    $('employeesTable')._rows = rows;
  } catch (error) { message('employeesMessage', error.message, 'error'); }
}

$('employeesTable').addEventListener('click', async event => {
  const button = event.target.closest('[data-employee-action]');
  if (!button) return;
  const id = Number(button.dataset.id);
  const employee = ($('employeesTable')._rows || []).find(row => row.id === id);
  if (!employee) return;
  const action = button.dataset.employeeAction;
  if (action === 'detail') {
    message('employeesMessage', `${employee.full_name} (${employee.employee_code}) · ${employee.department} · ${employee.position} · ${employee.has_face ? 'Đã đăng ký ' + employee.sample_count + ' frame' : 'Chưa có khuôn mặt'}.`);
    return;
  }
  if (action === 'reenroll') {
    if (employee.has_face && !confirm(`Xóa hồ sơ khuôn mặt cũ của ${employee.full_name} để đăng ký lại?`)) return;
    if (employee.has_face) {
      try { await api('/api/face/profiles/' + id, { method: 'DELETE' }); }
      catch (error) { return message('employeesMessage', error.message, 'error'); }
    }
    selectEmployee(employee);
    await showView('register');
    message('registerMessage', `Đã chọn ${employee.full_name}. Bật camera, xác nhận đồng ý và đăng ký 4 frame.`);
    return;
  }
  if (action === 'delete-face') {
    if (!confirm(`Xóa vĩnh viễn embedding khuôn mặt của ${employee.full_name}? Lịch sử chấm công vẫn được giữ.`)) return;
    try { await api('/api/face/profiles/' + id, { method: 'DELETE' }); message('employeesMessage', 'Đã xóa hồ sơ khuôn mặt.', 'success'); await loadEmployees(); }
    catch (error) { message('employeesMessage', error.message, 'error'); }
    return;
  }
  if (action === 'toggle') {
    try { await patch('/api/employees/' + id, { is_active: !employee.is_active }); message('employeesMessage', 'Đã cập nhật trạng thái nhân viên.', 'success'); await loadEmployees(); }
    catch (error) { message('employeesMessage', error.message, 'error'); }
  }
});

function selectEmployee(employee) {
  state.selectedEmployeeId = employee.id;
  $('selectedEmployee').textContent = `Đang đăng ký cho: ${employee.full_name} (${employee.employee_code})`;
  $('enrollButton').disabled = !state.stream || state.cameraKind !== 'register';
  $('enrollProgressBar').style.width = '0%';
  $('enrollProgress').textContent = '0 / 4 frame';
}
$('employeeForm').addEventListener('submit', async event => {
  event.preventDefault();
  const form = event.currentTarget;
  const button = form.querySelector('button[type="submit"]');
  button.disabled = true;
  try {
    const employee = await post('/api/employees', Object.fromEntries(new FormData(form)));
    selectEmployee(employee);
    message('registerMessage', `Đã tạo ${employee.full_name}. Bật camera, xác nhận đồng ý rồi bắt đầu đăng ký.`, 'success');
    form.reset();
  } catch (error) { message('registerMessage', error.message, 'error'); }
  finally { button.disabled = false; }
});

async function loadAttendance() {
  const form = $('attendanceFilter');
  const params = new URLSearchParams();
  if (form.elements.work_date.value) params.set('work_date', form.elements.work_date.value);
  if (form.elements.employee_code.value.trim()) params.set('employee_code', form.elements.employee_code.value.trim());
  try {
    const rows = await api('/api/attendance' + (params.size ? '?' + params : ''));
    $('attendanceTable').innerHTML = table(
      ['Nhân viên', 'Ngày', 'Giờ vào', 'Giờ ra', 'Trạng thái', 'Nguồn'],
      rows.map(row => `<tr><td><strong>${escapeHtml(row.full_name)}</strong><small>${escapeHtml(row.employee_code)}</small></td><td>${shortDate(row.work_date)}</td><td>${shortTime(row.check_in)}</td><td>${shortTime(row.check_out)}</td><td><span class="badge ${row.check_out ? '' : 'warn'}">${row.check_out ? 'Hoàn tất' : 'Đã vào'}</span></td><td>${escapeHtml(row.source)}</td></tr>`),
      'Không có lượt chấm công phù hợp.'
    );
  } catch (error) { $('attendanceTable').innerHTML = `<div class="empty-table">${escapeHtml(error.message)}</div>`; }
}
$('attendanceFilter').addEventListener('submit', event => { event.preventDefault(); loadAttendance(); });
$('clearFilter').addEventListener('click', () => { $('attendanceFilter').reset(); loadAttendance(); });

async function loadSettings() {
  try {
    const status = await api('/api/face/status');
    $('settingModel').textContent = status.model;
    $('settingProvider').textContent = status.provider;
    $('settingThreshold').textContent = status.match_threshold;
    $('settingMargin').textContent = status.second_best_margin;
  } catch { /* Header already displays connection status. */ }
}

function videoFor(kind) { return $(kind + 'Video'); }
function captureFrame(kind) {
  const video = videoFor(kind);
  if (!state.stream || state.cameraKind !== kind || !video.videoWidth) throw new Error('Camera chưa có hình ảnh.');
  const scale = Math.min(1, 960 / Math.max(video.videoWidth, video.videoHeight));
  const canvas = document.createElement('canvas');
  canvas.width = Math.max(1, Math.round(video.videoWidth * scale));
  canvas.height = Math.max(1, Math.round(video.videoHeight * scale));
  canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL('image/jpeg', .86);
}
function clearOverlay(kind) {
  const canvas = $(kind + 'Overlay');
  canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
}
function drawFaces(kind, result) {
  const video = videoFor(kind);
  const canvas = $(kind + 'Overlay');
  const bounds = video.getBoundingClientRect();
  canvas.width = bounds.width;
  canvas.height = bounds.height;
  const ctx = canvas.getContext('2d');
  const scale = Math.min(bounds.width / result.width, bounds.height / result.height);
  const offsetX = (bounds.width - result.width * scale) / 2;
  const offsetY = (bounds.height - result.height * scale) / 2;
  ctx.lineWidth = 3;
  ctx.font = 'bold 15px Segoe UI, Arial';
  for (const face of result.faces) {
    const [x1, y1, x2, y2] = face.bbox;
    const x = x1 * scale + offsetX, y = y1 * scale + offsetY;
    const width = (x2 - x1) * scale, height = (y2 - y1) * scale;
    ctx.strokeStyle = face.quality_ok ? '#68efad' : '#ffb86d';
    ctx.fillStyle = ctx.strokeStyle;
    ctx.strokeRect(x, y, width, height);
    ctx.fillText(face.quality_ok ? 'Mặt đạt chất lượng' : 'Cần cải thiện ảnh', x, Math.max(19, y - 8));
  }
}
async function preview(kind) {
  if (state.previewBusy || state.cameraKind !== kind || !state.stream || state.enrolling) return;
  state.previewBusy = true;
  try {
    const result = await post('/api/face/preview', { image: captureFrame(kind) });
    if (state.cameraKind !== kind) return;
    drawFaces(kind, result);
    $(kind + 'Hint').textContent = result.guidance;
  } catch (error) {
    if (state.cameraKind === kind) $(kind + 'Hint').textContent = error.message;
  } finally { state.previewBusy = false; }
}
function startPreview(kind) {
  if (state.previewTimer) clearInterval(state.previewTimer);
  preview(kind);
  state.previewTimer = setInterval(() => preview(kind), 1000 / state.fps);
}
async function listDevices() {
  try {
    const devices = (await navigator.mediaDevices.enumerateDevices()).filter(device => device.kind === 'videoinput');
    for (const kind of ['kiosk', 'register']) {
      const select = $(kind + 'Devices');
      const selected = select.value;
      select.replaceChildren(new Option('Camera mặc định', ''));
      devices.forEach((device, index) => select.add(new Option(device.label || `Camera ${index + 1}`, device.deviceId)));
      if ([...select.options].some(option => option.value === selected)) select.value = selected;
    }
  } catch { /* Device list is optional; getUserMedia will report camera errors. */ }
}
function setCameraUi(kind, active, text) {
  $(kind + 'CameraStatus').textContent = text;
  $(kind + 'Live').textContent = active ? 'LIVE' : 'OFFLINE';
  $(kind + 'Live').classList.toggle('online', active);
  $(kind + 'Placeholder').hidden = active;
  $(kind + 'Start').disabled = active;
  $(kind + 'Stop').disabled = !active;
  $('recognizeButton').disabled = !(active && kind === 'kiosk');
  $('enrollButton').disabled = !(active && kind === 'register' && state.selectedEmployeeId);
}
function stopCamera() {
  state.cameraRequest += 1;
  if (state.previewTimer) clearInterval(state.previewTimer);
  state.previewTimer = null;
  if (state.stream) state.stream.getTracks().forEach(track => { track.onended = null; track.stop(); });
  state.stream = null;
  const oldKind = state.cameraKind;
  state.cameraKind = null;
  for (const kind of ['kiosk', 'register']) {
    videoFor(kind).srcObject = null;
    clearOverlay(kind);
    setCameraUi(kind, false, 'Camera đang tắt');
  }
  if (oldKind === 'kiosk') clearIdentity();
}
async function startCamera(kind) {
  stopCamera();
  const requestId = state.cameraRequest;
  setCameraUi(kind, false, 'Đang xin quyền camera...');
  let timeoutId;
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error('Trình duyệt không hỗ trợ camera trên trang này. Dùng Chrome/Edge tại 127.0.0.1.');
    const deviceId = $(kind + 'Devices').value;
    const mediaPromise = navigator.mediaDevices.getUserMedia({ video: deviceId ? { deviceId: { exact: deviceId } } : { facingMode: 'user' }, audio: false });
    mediaPromise.then(stream => {
      if (requestId !== state.cameraRequest) stream.getTracks().forEach(track => track.stop());
    }).catch(() => {});
    const stream = await Promise.race([
      mediaPromise,
      new Promise((_, reject) => { timeoutId = setTimeout(() => reject(new Error('Hết thời gian chờ quyền camera. Hãy thử trong Chrome/Edge và cấp quyền camera.')), 15000); }),
    ]);
    if (requestId !== state.cameraRequest || state.view !== kind) {
      stream.getTracks().forEach(track => track.stop());
      return;
    }
    state.stream = stream;
    state.cameraKind = kind;
    const video = videoFor(kind);
    video.srcObject = stream;
    await video.play();
    stream.getVideoTracks()[0].onended = () => {
      stopCamera();
      setCameraUi(kind, false, 'Camera mất kết nối. Hãy bật lại.');
    };
    setCameraUi(kind, true, 'Camera đang hoạt động');
    await listDevices();
    startPreview(kind);
  } catch (error) {
    if (requestId !== state.cameraRequest) return;
    stopCamera();
    let text = 'Không mở được camera: ' + error.message;
    if (error.name === 'NotAllowedError') text = 'Bạn đã từ chối quyền camera. Hãy cấp quyền trong trình duyệt rồi thử lại.';
    if (error.name === 'NotFoundError' || error.name === 'OverconstrainedError') text = 'Không tìm thấy webcam phù hợp. Hãy kiểm tra thiết bị hoặc chọn camera khác.';
    if (error.name === 'NotReadableError') text = 'Webcam đang được ứng dụng khác sử dụng hoặc mất kết nối.';
    setCameraUi(kind, false, text);
    $(kind + 'Hint').textContent = text;
    if (kind === 'kiosk') message('kioskMessage', text, 'error');
    else message('registerMessage', text, 'error');
  } finally {
    if (timeoutId) clearTimeout(timeoutId);
  }
}
for (const kind of ['kiosk', 'register']) {
  $(kind + 'Start').addEventListener('click', () => startCamera(kind));
  $(kind + 'Stop').addEventListener('click', stopCamera);
  $(kind + 'Devices').addEventListener('change', () => { if (state.cameraKind === kind) startCamera(kind); });
}
$('fpsSelect').addEventListener('change', event => {
  state.fps = Math.max(1, Math.min(3, Number(event.target.value) || 2));
  if (state.cameraKind) startPreview(state.cameraKind);
});

function clearIdentity() {
  state.recognitionToken = null;
  $('identityPhoto').removeAttribute('src');
  $('identityCard').hidden = true;
  $('identityEmpty').hidden = false;
  $('checkInButton').disabled = true;
  $('checkOutButton').disabled = true;
}
$('recognizeButton').addEventListener('click', async () => {
  const button = $('recognizeButton');
  button.disabled = true;
  clearIdentity();
  try {
    const frame = captureFrame('kiosk');
    message('kioskMessage', 'InsightFace đang nhận diện...');
    const result = await post('/api/face/recognize', { image: frame });
    if (!result.recognized) return message('kioskMessage', result.message, 'error');
    state.recognitionToken = result.recognition_token;
    $('identityPhoto').src = frame;
    $('identityName').textContent = result.employee.full_name;
    $('identityCode').textContent = result.employee.employee_code;
    $('identityDepartment').textContent = result.employee.department + ' · ' + result.employee.position;
    $('identityScore').textContent = result.employee.similarity.toFixed(4);
    $('identityEmpty').hidden = true;
    $('identityCard').hidden = false;
    $('checkInButton').disabled = false;
    $('checkOutButton').disabled = false;
    message('kioskMessage', `Đã nhận diện ${result.employee.full_name}. Chọn CHECK-IN hoặc CHECK-OUT trong 45 giây.`, 'success');
  } catch (error) { message('kioskMessage', error.message, 'error'); }
  finally { button.disabled = !state.stream || state.cameraKind !== 'kiosk'; }
});
for (const [id, action] of [['checkInButton', 'check-in'], ['checkOutButton', 'check-out']]) {
  $(id).addEventListener('click', async () => {
    if (!state.recognitionToken) return message('kioskMessage', 'Hãy nhận diện lại trước khi chấm công.', 'error');
    const token = state.recognitionToken;
    clearIdentity();
    try {
      const result = await post('/api/attendance/' + action, { recognition_token: token });
      message('kioskMessage', `Xin chào ${result.full_name}! ${action === 'check-in' ? 'CHECK-IN' : 'CHECK-OUT'} THÀNH CÔNG · ${shortTime(result.timestamp)} · ${shortDate(result.work_date)}. Dữ liệu đã lưu vào SQLite.`, 'success');
    } catch (error) { message('kioskMessage', error.message + ' Hãy nhận diện lại nếu muốn thử tiếp.', 'error'); }
  });
}

const delay = ms => new Promise(resolve => setTimeout(resolve, ms));
$('enrollButton').addEventListener('click', async () => {
  if (!state.selectedEmployeeId) return message('registerMessage', 'Hãy tạo hoặc chọn nhân viên trước.', 'error');
  if (!$('consentCheck').checked) return message('registerMessage', 'Cần xác nhận đồng ý trước khi thu thập khuôn mặt.', 'error');
  if (state.cameraKind !== 'register' || !state.stream) return message('registerMessage', 'Hãy bật camera trước.', 'error');
  state.enrolling = true;
  $('enrollButton').disabled = true;
  if (state.previewTimer) clearInterval(state.previewTimer);
  state.previewTimer = null;
  const frames = [];
  const unique = new Set();
  try {
    for (let attempts = 0; attempts < 12 && frames.length < 4; attempts++) {
      if (!state.stream || state.cameraKind !== 'register') throw new Error('Camera đã tắt trong khi đăng ký.');
      await delay(800);
      const frame = captureFrame('register');
      if (unique.has(frame)) continue;
      const previewResult = await post('/api/face/preview', { image: frame });
      drawFaces('register', previewResult);
      if (previewResult.faces.length !== 1 || !previewResult.faces[0].quality_ok) {
        message('registerMessage', previewResult.guidance + ' Đang thử frame tiếp theo.', 'error');
        continue;
      }
      unique.add(frame);
      frames.push(frame);
      $('enrollProgressBar').style.width = (frames.length * 25) + '%';
      $('enrollProgress').textContent = frames.length + ' / 4 frame';
      message('registerMessage', `Đã thu thập ${frames.length}/4 frame đạt chất lượng.`);
    }
    if (frames.length !== 4) throw new Error('Chưa thu đủ 4 frame đạt chất lượng. Hãy cải thiện ánh sáng và thử lại.');
    message('registerMessage', 'Đang tạo embedding đại diện và kiểm tra trùng khuôn mặt...');
    const result = await post('/api/face/enroll', { employee_id: state.selectedEmployeeId, consent: true, frames });
    message('registerMessage', `Đăng ký thành công ${result.full_name} (${result.employee_code}) với ${result.sample_count} frame.`, 'success');
    state.selectedEmployeeId = null;
    $('selectedEmployee').textContent = 'Đăng ký xong. Tạo hoặc chọn nhân viên khác để tiếp tục.';
    $('consentCheck').checked = false;
  } catch (error) { message('registerMessage', error.message, 'error'); }
  finally {
    frames.length = 0;
    state.enrolling = false;
    if (state.stream && state.cameraKind === 'register') startPreview('register');
    $('enrollButton').disabled = !state.selectedEmployeeId || state.cameraKind !== 'register';
  }
});

async function initialize() {
  try {
    const status = await api('/api/face/status');
    const ready = status.ready;
    $('sidebarStatus').textContent = ready ? `${status.model} · CPU sẵn sàng` : 'Model chưa sẵn sàng';
    $('topStatus').textContent = ready ? 'Model sẵn sàng' : 'Model chưa tải';
    for (const dot of [$('sidebarDot'), $('topDot')]) dot.classList.add(ready ? 'ready' : 'error');
    if (!ready) message('kioskMessage', status.error || 'Model chưa tải. Kiểm tra cửa sổ máy chủ.', 'error');
  } catch (error) {
    $('sidebarStatus').textContent = 'Không kết nối backend';
    $('topStatus').textContent = 'Mất kết nối';
    for (const dot of [$('sidebarDot'), $('topDot')]) dot.classList.add('error');
  }
  await loadDashboard();
}
initialize();
