// <rc-choice>: a one-of-N button group (#420 option D spike). Light DOM, no shadow, so the page's token CSS applies.
//   <rc-choice id="cold" label="Oven start" value="1"><button data-v="1">Cold start</button><button data-v="0">Preheated</button></rc-choice>
// Each <button data-v> is an option. `value` (property or attribute) is the chosen data-v; a click or arrow key sets it
// and fires a bubbling `change`. A value matching no option leaves nothing chosen (the first option stays tabbable).
// Roles: the group is a radiogroup, the buttons radios with aria-checked and a roving tabindex.
class RcChoice extends HTMLElement {
  static observedAttributes = ['value', 'label'];
  connectedCallback() {
    this.setAttribute('role', 'radiogroup');
    if (this.hasAttribute('label')) this.setAttribute('aria-label', this.getAttribute('label'));
    if (!this._wired) {
      this._wired = true;
      this.addEventListener('click', e => { const b = e.target.closest('button'); if (b && this.contains(b)) this._pick(b); });
      this.addEventListener('keydown', e => this._key(e));
      // options added later (a page fills some groups after load) are picked up
      new MutationObserver(() => this._sync()).observe(this, { childList: true });
    }
    this._sync();
  }
  attributeChangedCallback(name, _, v) {
    if (name === 'label' && this.isConnected) this.setAttribute('aria-label', v ?? '');
    if (name === 'value') this._sync();
  }
  get options() { return [...this.querySelectorAll('button[data-v]')]; }
  get value() { return this.getAttribute('value') ?? ''; }
  set value(v) { this.setAttribute('value', String(v ?? '')); }
  _pick(b) {
    if (b.dataset.v === this.value) return;
    this.value = b.dataset.v;
    this.dispatchEvent(new Event('change', { bubbles: true }));
  }
  _key(e) {
    const o = this.options, i = o.indexOf(document.activeElement);
    const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
    const to = e.key === 'Home' ? 0 : e.key === 'End' ? o.length - 1 : step && i >= 0 ? (i + step + o.length) % o.length : -1;
    if (to < 0) return;
    e.preventDefault(); o[to].focus(); this._pick(o[to]);
  }
  _sync() {
    const o = this.options, on = o.findIndex(b => b.dataset.v === this.value);
    o.forEach((b, i) => {
      b.type = 'button'; b.setAttribute('role', 'radio');
      b.setAttribute('aria-checked', String(i === on));
      b.tabIndex = i === (on < 0 ? 0 : on) ? 0 : -1;
    });
  }
}
if (!customElements.get('rc-choice')) customElements.define('rc-choice', RcChoice);
