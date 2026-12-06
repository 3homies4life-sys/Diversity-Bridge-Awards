/* Progressive enhancement only: the server validates every submitted choice. */
(() => {
  'use strict';
  const data = document.getElementById('partner-choices');
  if (!data) return;
  const choices = JSON.parse(data.textContent);
  const edition = document.getElementById('id_edition');
  const placement = document.getElementById('id_slot_type');
  const category = document.getElementById('id_category');
  const wrapper = document.querySelector('[data-partner-category]');
  const status = document.getElementById('partner-availability');
  const occupied = document.querySelector('#partner-occupied ul');
  function options(select, items, prompt, keep) {
    select.replaceChildren(new Option(prompt, ''));
    items.forEach(item => select.add(new Option(item.label, item.value)));
    select.value = items.some(item => item.value === keep) ? keep : '';
  }
  function visibility() {
    const isCategory = placement.value === 'category';
    wrapper.hidden = !isCategory;
    category.disabled = !isCategory;
    // Keep blank-category recovery server-side for one clear task-specific message.
    category.required = false;
    if (!isCategory) category.value = '';
  }
  function update(changedEdition = false) {
    const current = choices[edition.value] || {slots: [], awards: [], occupied: []};
    const previousPlacement = placement.value;
    const previousCategory = changedEdition ? '' : category.value;
    options(placement, current.slots, 'Choose a placement', previousPlacement);
    options(category, current.awards, 'Choose the award this partner supports', previousCategory);
    occupied.replaceChildren();
    current.occupied.forEach(partner => {
      const li = document.createElement('li');
      const a = document.createElement('a');
      a.href = partner.url;
      a.textContent = 'Edit existing partner — ' + partner.label;
      li.append(a); occupied.append(li);
    });
    if (!current.occupied.length) {
      const li = document.createElement('li'); li.textContent = 'No other partners assigned.'; occupied.append(li);
    }
    status.textContent = !edition.value ? 'Choose an edition to see its available places.' :
      !current.slots.length ? 'All partner places are assigned. Edit an existing partner above.' :
      `${current.awards.length} Category places available. Assigned places are listed above for editing.`;
    visibility();
  }
  edition.addEventListener('change', () => update(true));
  placement.addEventListener('change', visibility);
  update();
})();
