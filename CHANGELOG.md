# Changelog

## 25 December 2026

### Added

- A new leads page: chat, bookings, numbers and the admin's switch, for laptop and phone.
- Bookings from Airbnb, Booking.com and other iCal calendars, read every 30 minutes, and an iCal address with your own bookings for them.
- Numbers: from first chat to deal, first answer time, AI cost, nights booked. Search and CSV download.
- `tools/demo.py`: try the page with made-up chats.
- `tools/setup.py` copies the kit into Hermes or updates it, `tools/check.py` says what is missing.
- Notices on WhatsApp link to the chat they are about.
- A token and a login form for the page, required when it is opened to other devices.
- Tests for every part, and documentation in `docs/`.

### Changed

- The plugin is split into small modules, and `business.yaml` is checked when it is loaded.
- Models: Claude Sonnet 5.5 and Haiku 5.5.
- Every example uses an invented business.

### Removed

- The agent instructions file.

### Fixed

- A broken settings file or a failing guard let messages through without rules. They are dropped now.
- Bookings could overlap. The second one is refused.
- A guest leaving today still blocked tonight.
- Strangers could be given an owner's own number.
- The peak calendar used the PC's clock instead of the business's time zone.
- The simulator only ran for the rental.

## 2 November 2026

- First version: the admin plugin, routing between owners and customers, the leads page, three personas and the simulator.
