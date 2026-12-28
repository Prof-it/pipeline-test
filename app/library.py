"""Reservation rules of a small city library. No network and no framework, so unit tests are fast."""


class Refused(Exception):
    """A business rule refused the request."""


class Library:
    def __init__(self, books, max_reservations):
        self._books = dict(books)
        self._max = max_reservations
        self._reservations = {}  # book id -> reader

    def books(self):
        return [
            {"id": book_id, "title": title, "available": book_id not in self._reservations}
            for book_id, title in sorted(self._books.items())
        ]

    def reserve(self, book_id, reader):
        if not reader:
            raise Refused("reader is required")
        if book_id not in self._books:
            raise Refused("unknown book")
        if book_id in self._reservations:
            raise Refused("book is already reserved")
        if sum(1 for r in self._reservations.values() if r == reader) >= self._max:
            raise Refused("reservation limit reached")
        self._reservations[book_id] = reader

    def cancel(self, book_id, reader):
        if self._reservations.get(book_id) != reader:
            raise Refused("no such reservation")
        del self._reservations[book_id]
