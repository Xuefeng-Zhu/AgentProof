const examples = {
  tasks: ['tasks', 'Enter "Oats" in "New task", click "Add", then verify "Oats" is visible.'],
  shop: ['shop', 'Select "Large" from "Size", click "Add to cart", then verify "Large notebook added".'],
  fail: ['shop', 'Click "Add to cart", then verify "Large notebook added".']
}
const workflow = document.querySelector('#workflow')
for (const button of document.querySelectorAll('[data-example]')) {
  button.addEventListener('click', () => {
    const [path, steps] = examples[button.dataset.example]
    workflow.elements.url.value = 'https://demo.proofofuse.test/' + path
    workflow.elements.workflow.value = steps
    workflow.elements.workflow.focus()
    workflow.querySelector('[role=status]').textContent = 'This demo runs inside the browser worker. Edit the steps or run as shown.'
  })
}
for (const form of document.querySelectorAll('form')) {
  form.addEventListener('submit', async event => {
    event.preventDefault()
    const fields = Object.fromEntries(new FormData(form))
    const button = form.querySelector('[type=submit]')
    const status = form.querySelector('[role=status]')
    const label = button.textContent
    if (form !== workflow) {
      fields.qty = Number(fields.qty)
      fields.price = Number(fields.price).toFixed(2)
    }
    for (const control of form.elements) control.disabled = true
    button.textContent = 'Running…'
    status.textContent = 'Checking in a fresh browser. Your report will open here.'
    try {
      const response = await fetch('/runs', {
        method: 'POST', headers: {'Content-Type':'application/json'},
        body: JSON.stringify(fields)
      })
      const result = await response.json()
      if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check the form values and try again.')
      location.assign(result.url)
    } catch (error) {
      status.textContent = error.message
    } finally {
      for (const control of form.elements) control.disabled = false
      button.textContent = label
    }
  })
}
