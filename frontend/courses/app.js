const $ = id => document.getElementById(id)
if (location.hash) {
  sessionStorage.setItem('teacherToken', location.hash.slice(1))
  history.replaceState(null, '', location.pathname)
}

let data, student
const selected = new Set()
const key = s => JSON.stringify([s.course, s.revision, s.chapter, s.kp])
let assigned, lessons, controls

function node(tag, text, className) {
  const el = document.createElement(tag)
  if (text != null) el.textContent = text
  if (className) el.className = className
  return el
}

function roster() {
  const list = $('students')
  list.replaceChildren()
  for (const s of data.students) {
    if (![s.name, s.id].some(value => String(value).includes($('search').value.trim()))) continue
    const button = node('button', null, 'student')
    const info = node('span', s.name)
    info.append(node('small', s.id))
    button.append(node('span', Array.from(s.name)[0], 'avatar'), info)
    button.setAttribute('aria-pressed', s.id === student?.id)
    button.onclick = () => {
      if (s.id === student?.id) return
      student = s
      $('message').textContent = ''
      render()
    }
    list.append(button)
  }
  if (!list.childElementCount) list.append(node('p', '没有符合条件的学生'))
}

function sync() {
  for (const [box, ids] of controls) {
    const count = ids.filter(id => selected.has(id)).length
    box.checked = count > 0 && count === ids.length
    box.indeterminate = count > 0 && !box.checked
  }
  const existing = [...selected].filter(id => assigned.has(id)).length
  const pending = selected.size - existing
  $('summary').textContent = selected.size ? '已选 ' + selected.size + ' 项' : '可跨章节勾选知识点'
  $('clear').disabled = !selected.size
  $('assign').disabled = !pending || !student
  $('revoke').disabled = !existing || !student
  $('assign').textContent = pending ? '分配 ' + pending + ' 项' : '分配课程'
  $('revoke').textContent = existing ? '撤销 ' + existing + ' 项' : '撤销分配'
}

function scope(type, title, rows, note) {
  const label = node('label', null, type)
  const box = node('input')
  box.type = 'checkbox'
  box.disabled = !rows.length || !student
  const ids = rows.map(row => key(row.selection))
  controls.set(box, ids)
  box.onchange = () => {
    for (const id of ids) box.checked ? selected.add(id) : selected.delete(id)
    sync()
  }
  const name = node('span', title)
  if (note) name.append(node('small', note))
  label.append(box, name)
  if (type !== 'lesson') label.append(node('em', rows.length + ' 项'))
  else if (assigned.has(ids[0])) label.append(node('em', assigned.get(ids[0]).completed ? '已完成' : '已分配'))
  $('catalog').append(label)
}

function render() {
  selected.clear()
  roster()
  assigned = new Map(data.assignments.filter(a => a.student === student?.id).map(a => [key(a), a]))
  controls = new Map()
  lessons = data.courses.flatMap(course => course.lessons.map(({ chapter, kp, title }) => ({
    course, title, selection: { course: course.id, revision: course.revision, chapter, kp },
  })))
  $('catalog').replaceChildren()
  $('catalog').scrollTop = 0
  if (!lessons.length) $('catalog').append(node('p', '暂无可分配的已发布课程'))
  const current = lessons.filter(row => assigned.has(key(row.selection)))
  const done = current.filter(row => assigned.get(key(row.selection)).completed).length
  $('name').textContent = student ? student.name + ' · 学习进度' : '暂无学生'
  const stats = node('div', '已完成 / 已分配', 'stats')
  const bar = node('progress')
  bar.max = current.length || 1
  bar.value = done
  stats.append(node('strong', done + ' / ' + current.length), bar)
  $('progress').replaceChildren(stats)
  if (!current.length) $('progress').append(node('p', '当前版本尚未分配知识点'))
  for (const [subject, rows] of Map.groupBy(lessons, row => row.course.subject)) {
    scope('subject', subject, rows)
    for (const [course, items] of Map.groupBy(rows, row => row.course)) {
      scope('course', course.title, items, '版本 ' + String(course.revision).slice(0, 10))
      for (const [chapter, group] of Map.groupBy(items, row => row.selection.chapter)) {
        const heading = chapter.replace(/\.html?$/i, '')
        scope('chapter', heading, group)
        const record = node('div', null, 'record')
        record.append(node('strong', course.title), node('p', heading))
        for (const row of group) {
          scope('lesson', row.title, [row])
          const assignment = assigned.get(key(row.selection))
          if (!assignment) continue
          const line = node('div', null, 'row')
          line.append(node('span', row.title), node('em', assignment.completed ? '已完成' : '未完成'))
          record.append(line)
        }
        if (record.childElementCount > 2) $('progress').append(record)
      }
    }
  }
  sync()
}

async function request(action = 'courses') {
  const mutation = action !== 'courses'
  const options = { headers: { Authorization: 'Bearer ' + sessionStorage.getItem('teacherToken') } }
  if (mutation) {
    const selections = lessons.map(row => row.selection).filter(s =>
      selected.has(key(s)) && assigned.has(key(s)) === (action === 'revoke'))
    if (!selections.length || !student) return
    if (action === 'revoke' && !confirm('确认撤销 ' + student.name + ' 的 ' + selections.length + ' 项分配？')) return
    options.method = 'POST'
    options.headers['Content-Type'] = 'application/json'
    options.body = JSON.stringify({ student: student.id, selections })
  }
  $('workspace').inert = true
  $('reload').disabled = true
  $('message').className = ''
  $('message').textContent = '正在同步…'
  try {
    const response = await fetch('/api/' + action, options)
    const result = await response.json()
    if (!response.ok) throw new Error(result.error || '请求失败')
    data = result
    student = data.students.find(s => s.id === student?.id) || data.students[0]
    $('teacher').textContent = data.teacher
    $('demo').hidden = !data.demo
    render()
    $('workspace').hidden = false
    $('message').textContent = mutation ? (action === 'assign' ? '分配成功' : '已撤销分配') : '选择学生后，勾选科目、教材、章节或知识点。'
  } catch (error) {
    $('message').className = 'error'
    $('message').textContent = error.message + '。请刷新数据或重新打开教师链接。'
  } finally {
    $('workspace').inert = false
    $('reload').disabled = false
  }
}

$('search').oninput = roster
$('clear').onclick = () => { selected.clear(); sync() }
for (const action of ['assign', 'revoke']) $(action).onclick = () => request(action)
$('reload').onclick = () => request()
request()
