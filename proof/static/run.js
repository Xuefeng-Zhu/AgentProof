const form = document.querySelector('#run')
form?.addEventListener('submit', async event => {
  event.preventDefault()
  const { target, qty, price } = Object.fromEntries(new FormData(form))
  const button = form.querySelector('button')
  const status = form.querySelector('[role=status]')
  button.disabled = true
  button.textContent = 'Checking…'
  status.textContent = 'Running the export in a fresh browser and reading the downloaded PDF…'
  try {
    const response = await fetch('/runs', {
      method: 'POST', headers: {'Content-Type':'application/json'},
      body: JSON.stringify({target, qty: Number(qty), price: Number(price).toFixed(2)})
    })
    const result = await response.json()
    if (!response.ok) throw new Error(typeof result.detail === 'string' ? result.detail : 'Check the quantity and price.')
    location.assign(result.url)
  } catch (error) {
    status.textContent = error.message
    button.disabled = false
    button.textContent = 'Try again →'
  }
})
