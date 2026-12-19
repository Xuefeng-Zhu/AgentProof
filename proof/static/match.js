const form = document.querySelector('#match')
if (form) {
  const field = form.elements.need
  const status = form.querySelector('[role=status]')
  for (const button of form.querySelectorAll('[data-example]')) {
    button.addEventListener('click', () => {
      field.value = button.dataset.example
      status.textContent = ''
      field.focus()
    })
  }
  field.addEventListener('input', () => { status.textContent = '' })
  form.addEventListener('submit', async event => {
    event.preventDefault()
    const preview = event.submitter?.value !== 'run'
    const need = field.value.trim()
    if (need.length < 2) return
    for (const control of form.elements) control.disabled = true
    status.className = ''
    const message = preview ? 'Checking Agentverse listings' : 'Running three rounds on Agentverse'
    const start = Date.now()
    function progress() {
      status.textContent = message + '… ' + Math.floor((Date.now() - start) / 1000) + ' s'
    }
    progress()
    const timer = setInterval(progress, 1000)
    try {
      const params = new URLSearchParams({preview})
      if (document.querySelector('.limits')) params.set('inline_passes', 'false')
      const response = await fetch('/comparisons?' + params, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({need})
      })
      const result = await response.json()
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check the description and try again.')
      if (preview && result.answer) {
        status.className = 'response'
        status.replaceChildren()
        for (const [i, line] of result.answer.split('\n').entries()) {
          const row = document.createElement(i === 0 ? 'strong' : 'div')
          const url = line.match(/https:\/\/agentverse\.ai\/agents\/details\/agent1[a-z0-9]{59}\/profile$/)
          if (url) {
            row.textContent = line.slice(0, url.index)
            const link = document.createElement('a')
            link.href = url[0]
            link.textContent = 'Agentverse profile ↗'
            row.append(link)
          } else {
            row.textContent = line
          }
          status.append(row)
        }
      } else if (preview) {
        status.textContent = ['Preview only · No tests sent', ...result.tests.map((test, i) => (i + 1) + '. ' + test.question + (test.deadline_ms ? ' · ' + test.deadline_ms + ' ms limit' : '')),
          result.profiles.map(p => p.name).join('  ·  '), 'A live run searches again.'].join('\n')
      } else {
        location.assign(result.url)
      }
    } catch (error) {
      status.className = 'error'
      status.textContent = error.message
    } finally {
      clearInterval(timer)
      for (const control of form.elements) control.disabled = false
    }
  })
}
