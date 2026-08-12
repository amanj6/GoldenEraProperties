/* =============================================
   GOLDEN ERA PROPERTIES — SCRIPT.JS
   Interactivity & Form Validation
   ============================================= */

'use strict';

/* ── NAVBAR SCROLL BEHAVIOUR ── */
const header = document.getElementById('site-header');
const scrollThreshold = 50;

function handleScroll() {
  header.classList.toggle('scrolled', window.scrollY > scrollThreshold);
  backToTopBtn.style.opacity = window.scrollY > 400 ? '1' : '0';
  backToTopBtn.style.pointerEvents = window.scrollY > 400 ? 'auto' : 'none';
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

// Close menu when a link is clicked
navLinks.querySelectorAll('a').forEach(link => {
  link.addEventListener('click', () => {
    navLinks.classList.remove('open');
    navToggle.setAttribute('aria-expanded', 'false');
  });
});

/* ── ACTIVE NAV LINK ON SCROLL ── */
const sections = document.querySelectorAll('section[id]');
const navAnchors = document.querySelectorAll('.nav-links a[href^="#"]');

const sectionObserver = new IntersectionObserver(entries => {
  entries.forEach(entry => {
    if (entry.isIntersecting) {
      const id = entry.target.id;
      navAnchors.forEach(a => {
        const isMatch = a.getAttribute('href') === `#${id}`;
        a.style.color = isMatch && !a.classList.contains('nav-cta')
          ? 'var(--gold-light)'
          : '';
      });
    }
  });
}, { rootMargin: '-40% 0px -55% 0px' });

sections.forEach(s => sectionObserver.observe(s));

/* ── PROPERTY TABS (REMOVED — section deleted) ── */
// Property Types section was removed per user request.

/* ── LOGO CAROUSEL — INFINITE SCROLL ── */
// Duplicates all carousel items so the CSS animation loops seamlessly.
(function initCarousel() {
  const track = document.getElementById('carouselTrack');
  if (!track) return;

  // Clone all children and append them so we have 2× the items.
  // The CSS animation moves exactly 50%, landing back at the start → seamless loop.
  const items = Array.from(track.children);
  items.forEach(item => {
    const clone = item.cloneNode(true);
    clone.setAttribute('aria-hidden', 'true'); // clones are decorative
    track.appendChild(clone);
  });
})();

/* ── SCROLL-TRIGGERED ANIMATIONS ── */
const animEls = document.querySelectorAll(
  '.reason-card, .pillar-card, .partner-logo, .growth-stat-card, .yield-card, .about-feature, .city-bar-item, .comparison-card'
);

const animObserver = new IntersectionObserver(entries => {
  entries.forEach((entry, i) => {
    if (entry.isIntersecting) {
      const el = entry.target;
      const delay = parseFloat(el.dataset.delay || 0);
      setTimeout(() => {
        el.style.opacity = '1';
        el.style.transform = 'translateY(0)';
      }, delay);
      animObserver.unobserve(el);
    }
  });
}, { threshold: 0.1 });

animEls.forEach((el, i) => {
  el.style.opacity = '0';
  el.style.transform = 'translateY(20px)';
  el.style.transition = 'opacity 0.55s ease, transform 0.55s ease';
  el.dataset.delay = (i % 4) * 80; // stagger within rows
  animObserver.observe(el);
});

/* ── BACK TO TOP ── */
const backToTopBtn = document.getElementById('backToTop');
backToTopBtn.style.opacity = '0';
backToTopBtn.style.transition = 'opacity 0.3s ease';

backToTopBtn.addEventListener('click', () => {
  window.scrollTo({ top: 0, behavior: 'smooth' });
});

/* ── CONTACT FORM VALIDATION & SUBMISSION ── */
const form        = document.getElementById('contactForm');
const submitBtn   = document.getElementById('submitBtn');
const successMsg  = document.getElementById('formSuccess');

const validators = {
  name: (v) => {
    if (!v.trim()) return 'Please enter your full name.';
    if (v.trim().length < 2) return 'Name must be at least 2 characters.';
    return '';
  },
  email: (v) => {
    if (!v.trim()) return 'Please enter your email address.';
    if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v)) return 'Please enter a valid email address.';
    return '';
  },
  phone: (v) => {
    if (!v.trim()) return 'Please enter your phone number.';
    if (!/^[\+\d\s\-\(\)]{7,}$/.test(v)) return 'Please enter a valid phone number.';
    return '';
  },
  message: (v) => {
    if (!v.trim()) return 'Please enter your message.';
    if (v.trim().length < 10) return 'Message must be at least 10 characters.';
    return '';
  },
};

function validateField(fieldName, value) {
  const fn = validators[fieldName];
  return fn ? fn(value) : '';
}

function showError(fieldEl, msg) {
  fieldEl.classList.toggle('error', !!msg);
  const errEl = fieldEl.parentElement.querySelector('.form-error');
  if (errEl) errEl.textContent = msg;
}

// Real-time validation on blur
['name', 'email', 'phone', 'message'].forEach(name => {
  const el = document.getElementById(name);
  if (!el) return;
  el.addEventListener('blur', () => {
    showError(el, validateField(name, el.value));
  });
  el.addEventListener('input', () => {
    if (el.classList.contains('error')) {
      showError(el, validateField(name, el.value));
    }
  });
});

form.addEventListener('submit', async (e) => {
  e.preventDefault();

  // Validate all required fields
  let hasErrors = false;
  const fields = ['name', 'email', 'phone', 'message'];

  fields.forEach(name => {
    const el = document.getElementById(name);
    const error = validateField(name, el.value);
    showError(el, error);
    if (error) hasErrors = true;
  });

  if (hasErrors) return;

  // Gather form data
  const formData = {
    name:     document.getElementById('name').value.trim(),
    email:    document.getElementById('email').value.trim(),
    phone:    document.getElementById('phone').value.trim(),
    interest: document.getElementById('interest').value,
    message:  document.getElementById('message').value.trim(),
    timestamp: new Date().toISOString(),
  };

  // Loading state
  submitBtn.classList.add('loading');
  submitBtn.disabled = true;

  // Simulate async submission (replace with actual API endpoint)
  console.log('📨 Golden Era Properties — New Inquiry:', formData);

  await new Promise(resolve => setTimeout(resolve, 1500));

  // Success state
  submitBtn.classList.remove('loading');
  form.style.display = 'none';
  successMsg.hidden = false;
  successMsg.focus();

  // Optional: scroll to success message
  successMsg.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
});

/* ── SMOOTH SCROLL POLYFILL (fallback for older Safari) ── */
document.querySelectorAll('a[href^="#"]').forEach(anchor => {
  anchor.addEventListener('click', function (e) {
    const target = document.querySelector(this.getAttribute('href'));
    if (target) {
      e.preventDefault();
      target.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }
  });
});

/* ── INTERSECTION OBSERVER FOR YIELD BARS (re-trigger animation) ── */
const yieldBars = document.querySelectorAll('.yield-bar');
const barObserver = new IntersectionObserver(entries => {
  entries.forEach(entry => {
    if (entry.isIntersecting) {
      entry.target.style.animation = 'none';
      void entry.target.offsetWidth; // force reflow
      entry.target.style.animation = 'growBar 1.5s ease both';
      barObserver.unobserve(entry.target);
    }
  });
}, { threshold: 0.5 });

yieldBars.forEach(bar => barObserver.observe(bar));

/* ── KEYBOARD NAVIGATION TRAP FOR MOBILE MENU ── */
document.addEventListener('keydown', (e) => {
  if (e.key === 'Escape' && navLinks.classList.contains('open')) {
    navLinks.classList.remove('open');
    navToggle.setAttribute('aria-expanded', 'false');
    navToggle.focus();
  }
});
