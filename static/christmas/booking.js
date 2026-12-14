const $ = selector => document.querySelector(selector)
const form = $('form')
let office, days = {}, months = [], monthIndex = 0, day = '', time = '', revision = 0
const asDate = key => new Date(key + 'T12:00:00')
function label(key) {
  const d = asDate(key)
  return (d.getMonth()+1)+'月'+d.getDate()+'日 周'+'日一二三四五六'[d.getDay()]
}
function message(text) {
  $('#message').textContent = text
  $('#message').hidden = !text
}
async function get(url) {
  const data = await (await fetch(url, {cache:'no-store'})).json()
  if (!data.ok) throw new Error(data.error)
  return data
}
function choice(value, selected, disabled, click) {
  const button = document.createElement('button')
  button.type = 'button'
  button.textContent = value
  button.setAttribute('aria-pressed', String(selected))
  button.disabled = disabled
  button.onclick = click
  return button
}
function summary() {
  const end = time && (Number(time.slice(0,2))+2)+time.slice(2)
  const text = [office.name, day ? label(day) : '待选日期', time ? time+' – '+end : '待选时段'].join(' · ')
  document.querySelectorAll('.summary').forEach(el => el.textContent = text)
  $('#confirm').disabled = $('#continue').disabled = !time
  $('#continue').textContent = time ? '填写学生信息　→' : '选择时段后填写信息'
}
function calendar() {
  const prefix = months[monthIndex]
  $('#prev').disabled = monthIndex === 0
  $('#next').disabled = monthIndex >= months.length - 1
  $('#days').replaceChildren()
  $('#month').textContent = ''
  if (!prefix) return
  const first = asDate(prefix+'-01')
  $('#month').textContent = first.getFullYear()+' 年 '+(first.getMonth()+1)+' 月'
  const count = new Date(first.getFullYear(),first.getMonth()+1,0).getDate()
  for (let n=1; n<=count; n++) {
    const key = prefix+'-'+String(n).padStart(2,'0')
    const button = choice(n, key===day, !days[key], () => {
      message('')
      selectDay(key)
      $('#days [aria-pressed=true]').focus({preventScroll:true})
    })
    if (n===1) button.style.gridColumnStart = (first.getDay()+6)%7+1
    button.setAttribute('aria-label', label(key)+(days[key]?'':'，不可约'))
    $('#days').append(button)
  }
}
async function selectDay(key) {
  const request = ++revision
  day = key
  time = ''
  calendar()
  summary()
  $('#day').textContent = day ? label(day) : '本月暂无可约日期'
  const slots = $('#slots')
  slots.replaceChildren()
  if (!day) return
  slots.textContent = '加载中…'
  try {
    const data = await get('/api/availability?date='+day+'&loc='+office.id)
    if (revision !== request) return
    slots.replaceChildren()
    if (!data.slots.some(slot=>slot.is_available)) {
      slots.textContent = '当天已约满，请改选日期。'
      return
    }
    for (const slot of data.slots) {
      const button = choice(slot.time_slot,false,!slot.is_available,()=>{
        time = slot.time_slot
        message('')
        for (const el of slots.children) el.setAttribute('aria-pressed',String(el===button))
        summary()
      })
      slots.append(button)
    }
  } catch {
    if (revision === request) slots.textContent = '加载失败，请重新选择日期。'
  }
}
function changeMonth(index) {
  monthIndex = index
  selectDay(Object.keys(days).sort().find(k=>k.startsWith(months[index]) && days[k]) || '')
}
async function loadOffice(selected) {
  const request = ++revision
  office = selected
  for (const el of $('#offices').children) el.setAttribute('aria-pressed',String(el.value===String(office.id)))
  months = []
  monthIndex = 0
  time = day = ''
  summary()
  calendar()
  $('#slots').replaceChildren()
  $('#day').textContent = '正在加载日期…'
  try {
    const data = await get('/api/availability/month?loc='+office.id)
    if (revision !== request) return
    days = Object.fromEntries(Object.entries(data.open_days).filter(([key])=>key>data.start))
    const keys = Object.keys(days).sort()
    months = [...new Set(keys.map(k=>k.slice(0,7)))]
    changeMonth(Math.max(0,months.indexOf(keys.find(k=>days[k])?.slice(0,7))))
  } catch {
    if (revision===request) $('#day').textContent = '请重选办公室重试'
  }
}
$('#prev').onclick = () => changeMonth(monthIndex-1)
$('#next').onclick = () => changeMonth(monthIndex+1)
$('#continue').onclick = () => {
  form.classList.add('entering')
  $('#details h2').focus({preventScroll:true})
  window.scrollTo(0,0)
}
$('.edit').onclick = () => {
  form.classList.remove('entering')
  window.scrollTo(0,0)
}
form.onsubmit = async event => {
  event.preventDefault()
  if (!time || form.inert) return
  const body = {
    student_name: $('#student').value.trim(), advisor_name: $('#advisor').value.trim(),
    school: form.elements.university.value.trim(), notes: $('textarea').value.trim(),
    understands_basic_chinese: form.elements.can_read_basic_chinese.checked,
    location_id: office.id, appointment_time: day+'T'+time+':00'
  }
  message('')
  form.inert = true
  $('#confirm').disabled = true
  $('#confirm').textContent = '提交中…'
  try {
    const response = await fetch(form.action, {
      method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)
    })
    const result = await response.json()
    if (!response.ok || !result.ok) {
      message(result.error || '未能预约，请检查填写信息。')
      if (response.status===409 || result.error?.includes('时段')) {
        form.classList.remove('entering')
        loadOffice(office)
      }
      return
    }
    $('#who').textContent = body.student_name+' · '+body.school+' · 顾问 '+body.advisor_name
    form.hidden = true
    $('#receipt').hidden = false
    $('#receipt h2').focus({preventScroll:true})
  } catch {
    message('暂时无法确认预约结果，请先联系顾问核实，避免重复提交。')
  } finally {
    form.inert = false
    $('#confirm').disabled = !time
    $('#confirm').textContent = '确认预约　→'
    window.scrollTo(0,0)
  }
}
$('#prev').disabled = $('#next').disabled = true
get('/api/locations').then(({locations})=>{
  if (!locations.length) return message('暂无可预约办公室，请联系顾问。')
  for (const loc of locations) {
    const button = choice(loc.name,false,false,()=>{message('');loadOffice(loc)})
    button.value = loc.id
    $('#offices').append(button)
  }
  loadOffice(locations[0])
}).catch(()=>message('办公室加载失败，请刷新重试。'))
