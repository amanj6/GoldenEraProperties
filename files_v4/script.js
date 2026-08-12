/* =============================================
   GOLDEN ERA PROPERTIES — SCRIPT.JS
   Interactivity & Form Validation
   ============================================= */

'use strict';

/* ── BACK TO TOP — declared first so handleScroll can reference it ── */
const backToTopBtn = document.getElementById('backToTop');
backToTopBtn.style.opacity = '0';
backToTopBtn.style.transition = 'opacity 0.3s ease';
backToTopBtn.style.pointerEvents = 'none';

backToTopBtn.addEventListener('click', () => {
  window.scrollTo({ top: 0, behavior: 'smooth' });
});

/* ── NAVBAR SCROLL BEHAVIOUR ── */
const header = document.getElementById('site-header');

function handleScroll() {
  header.classList.toggle('scrolled', window.scrollY > 50);
  const show = window.scrollY > 400;
  backToTopBtn.style.opacity = show ? '1' : '0';
  backToTopBtn.style.pointerEvents = show ? 'auto' : 'none';
}

window.addEventListener('scroll', handleScroll, { passive: true });
handleScroll();

/* ── MOBILE NAV TOGGLE ── */
const navToggle = document.getElementById('navToggle');
const navLinks  = document.getElementById('navLinks');

navToggle.addEventListener('click', () => {
  const isOpen = navLinks.classList.toggle('open');
  navToggle.setAttribute('aria-expanded', isOpen);
  navToggle.setAttribute('aria-label', isOpen ? 'Close menu' : 'Open menu');
});

navLinks.querySelectorAll('a').forEach(link => {
  link.addEventListener('click', () => {
    navLinks.classList.remove('open');
    navToggle.setAttribute('aria-expanded', 'false');
  });
});

/* ── ACTIVE NAV LINK ON SCROLL ── */
const sections   = document.querySelectorAll('section[id]');
const navAnchors = document.querySelectorAll('.nav-links a[href^="#"]');

const sectionObserver = new IntersectionObserver(entries => {
  entries.forEach(entry => {
    if (entry.isIntersecting) {
      const id = entry.target.id;
      navAnchors.forEach(a => {
        const isMatch = a.getAttribute('href') === '#' + id;
        a.style.color = isMatch && !a.classList.contains('nav-cta') ? 'var(--gold-light)' : '';
      });
    }
  });
}, { rootMargin: '-40% 0px -55% 0px' });

sections.forEach(s => sectionObserver.observe(s));

/* ── LOGO CAROUSEL — INFINITE SCROLL ── */
(function initCarousel() {
  const track = document.getElementById('carouselTrack');
  if (!track) return;
  Array.from(track.children).forEach(item => {
    const clone = item.cloneNode(true);
    clone.setAttribute('aria-hidden', 'true');
    track.appendChild(clone);
  });
})();

/* ── SCROLL-TRIGGERED ENTRANCE ANIMATIONS ── */
// Note: .reason-card is excluded here — its front/back faces use their own
// CSS opacity transitions for the hover flip effect.
const animEls = document.querySelectorAll(
  '.pillar-card, .growth-stat-card, .yield-card, .about-feature, .city-bar-item'
);

const animObserver = new IntersectionObserver(entries => {
  entries.forEach(entry => {
    if (entry.isIntersecting) {
      const el = entry.target;
      setTimeout(() => {
        el.style.opacity = '1';
        el.style.transform = 'translateY(0)';
      }, parseFloat(el.dataset.delay || 0));
      animObserver.unobserve(el);
    }
  });
}, { threshold: 0.1 });

animEls.forEach((el, i) => {
  el.style.opacity = '0';
  el.style.transform = 'translateY(20px)';
  el.style.transition = 'opacity 0.55s ease, transform 0.55s ease';
  el.dataset.delay = (i % 4) * 80;
  animObserver.observe(el);
});

/* ── CONTACT FORM VALIDATION & SUBMISSION ── */
const form       = document.getElementById('contactForm');
const submitBtn  = document.getElementById('submitBtn');
const successMsg = document.getElementById('formSuccess');

const validators = {
  name:    v => !v.trim() ? 'Please enter your full name.' : v.trim().length < 2 ? 'Name must be at least 2 characters.' : '',
  email:   v => !v.trim() ? 'Please enter your email address.' : !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v) ? 'Please enter a valid email address.' : '',
  phone:   v => !v.trim() ? 'Please enter your phone number.' : !/^[\+\d\s\-\(\)]{7,}$/.test(v) ? 'Please enter a valid phone number.' : '',
  message: v => !v.trim() ? 'Please enter your message.' : v.trim().length < 10 ? 'Message must be at least 10 characters.' : '',
};

function showError(fieldEl, msg) {
  fieldEl.classList.toggle('error', !!msg);
  const errEl = fieldEl.parentElement.querySelector('.form-error');
  if (errEl) errEl.textContent = msg;
}

['name', 'email', 'phone', 'message'].forEach(name => {
  const el = document.getElementById(name);
  if (!el) return;
  el.addEventListener('blur', () => showError(el, validators[name](el.value)));
  el.addEventListener('input', () => { if (el.classList.contains('error')) showError(el, validators[name](el.value)); });
});

form.addEventListener('submit', async e => {
  e.preventDefault();
  let hasErrors = false;
  ['name', 'email', 'phone', 'message'].forEach(name => {
    const el = document.getElementById(name);
    const err = validators[name](el.value);
    showError(el, err);
    if (err) hasErrors = true;
  });
  if (hasErrors) return;

  submitBtn.classList.add('loading');
  submitBtn.disabled = true;

  console.log('Golden Era Properties — New Inquiry:', {
    name: document.getElementById('name').value.trim(),
    email: document.getElementById('email').value.trim(),
    phone: document.getElementById('phone').value.trim(),
    interest: document.getElementById('interest').value,
    message: document.getElementById('message').value.trim(),
  });

  await new Promise(resolve => setTimeout(resolve, 1500));

  submitBtn.classList.remove('loading');
  form.style.display = 'none';
  successMsg.hidden = false;
  successMsg.focus();
  successMsg.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
});

/* ── SMOOTH SCROLL (Safari fallback) ── */
document.querySelectorAll('a[href^="#"]').forEach(anchor => {
  anchor.addEventListener('click', function(e) {
    const target = document.querySelector(this.getAttribute('href'));
    if (target) { e.preventDefault(); target.scrollIntoView({ behavior: 'smooth', block: 'start' }); }
  });
});

/* ── YIELD BAR ANIMATION ── */
const barObserver = new IntersectionObserver(entries => {
  entries.forEach(entry => {
    if (entry.isIntersecting) {
      const bar = entry.target;
      bar.style.animation = 'none';
      void bar.offsetWidth;
      bar.style.animation = 'growBar 1.5s ease both';
      barObserver.unobserve(bar);
    }
  });
}, { threshold: 0.5 });

document.querySelectorAll('.yield-bar').forEach(bar => barObserver.observe(bar));

/* ── CLOSE MOBILE MENU ON ESC ── */
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && navLinks.classList.contains('open')) {
    navLinks.classList.remove('open');
    navToggle.setAttribute('aria-expanded', 'false');
    navToggle.focus();
  }
});
