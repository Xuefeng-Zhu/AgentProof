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
      const response = await fetch('/comparisons?preview=' + preview, {
        method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({need})
      })
      const result = await response.json()
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check the description and try again.')
      if (preview) {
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
