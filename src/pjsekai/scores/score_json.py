import bisect
import json
from dataclasses import dataclass
from typing import Any

from .meta import Meta
from .notes import *
from .score import Score
from .types import Fraction

__all__ = ['ScoreJson']


TICKS_PER_BEAT = 480


@dataclass
class _TickSegment:
    ticks: int
    bar: Fraction
    bar_length: Fraction


class _TickConverter:
    def __init__(self, events: list[dict[str, Any]]):
        self.segments: list[_TickSegment] = [_TickSegment(0, Fraction(0), Fraction(4))]

        for event in sorted(events, key=lambda x: (x.get('ticks', 0), x.get('id', 0))):
            if event.get('eventType') != 3:
                continue

            ticks = int(event.get('ticks', 0))
            bar_length = _parse_bar_length(event.get('changeValue'))
            bar = self.to_bar(ticks)

            if self.segments and self.segments[-1].ticks == ticks:
                self.segments[-1] = _TickSegment(ticks, bar, bar_length)
            else:
                self.segments.append(_TickSegment(ticks, bar, bar_length))

    def to_bar(self, ticks: int) -> Fraction:
        ticks = int(ticks)
        i = bisect.bisect_right([segment.ticks for segment in self.segments], ticks) - 1
        segment = self.segments[i]
        ticks_per_bar = TICKS_PER_BEAT * segment.bar_length
        return segment.bar + Fraction(ticks - segment.ticks, ticks_per_bar)


class ScoreJson(Score):
    """Score parsed from Project Sekai custom chart JSON."""

    @classmethod
    def open(cls, file: str, *args, **kwargs) -> 'ScoreJson':
        self = cls()
        with open(file, *args, **kwargs) as f:
            self._init_by_dict(json.load(f))

        return self

    @classmethod
    def load(cls, value: dict[str, Any] | str) -> 'ScoreJson':
        self = cls()
        if isinstance(value, str):
            value = json.loads(value)

        self._init_by_dict(value)
        return self

    def _init_by_dict(self, data: dict[str, Any]):
        chart = data.get('chart', data)

        self.meta = _parse_meta(data)
        self.notes = []
        self.events = []
        self.unknown_events: list[dict[str, Any]] = []
        self.unknown_notes: list[dict[str, Any]] = []

        event_data = chart.get('MusicScoreEventDataList', [])
        note_data = chart.get('NoteList', [])
        tick_converter = _TickConverter(event_data)

        self._init_events_by_data(event_data, tick_converter)
        self.events = _merge_events_by_bar(self.events)
        self._init_notes_by_data(note_data, tick_converter)
        self._init_notes()
        self._init_events()

    def _init_events_by_data(self, events: list[dict[str, Any]], tick_converter: _TickConverter):
        for event in events:
            event_type = event.get('eventType')
            bar = tick_converter.to_bar(event.get('ticks', 0))
            value = event.get('changeValue')

            if event_type == 0:
                self.events.append(Event(bar=bar, bpm=Fraction(value)))
            elif event_type == 3:
                self.events.append(Event(bar=bar, bar_length=_parse_bar_length(value)))
            elif event_type in (1, 2):
                # Current samples only contain the neutral value 1.0. Keep non-neutral
                # values visible for later investigation instead of guessing semantics.
                if value not in (None, 1, 1.0, '1', '1.0'):
                    self.unknown_events.append(event)
            else:
                self.unknown_events.append(event)

    def _init_notes_by_data(self, notes: list[dict[str, Any]], tick_converter: _TickConverter):
        notes_by_id = {note['id']: note for note in notes}
        handled_ids: set[int] = set()
        channel = 0

        for note in sorted(notes, key=lambda x: (x.get('ticks', 0), x.get('id', 0))):
            if note['id'] in handled_ids:
                continue

            if _is_chain_start(note):
                channel += 1
                for chain_note in _iter_chain(note, notes_by_id):
                    handled_ids.add(chain_note['id'])
                    self._append_note(chain_note, tick_converter, channel=channel)
            else:
                handled_ids.add(note['id'])
                self._append_note(note, tick_converter, channel=0)

    def _append_note(self, note: dict[str, Any], tick_converter: _TickConverter, channel: int):
        bar = tick_converter.to_bar(note.get('ticks', 0))
        lane = _lane(note)
        width = _width(note)
        critical = note.get('type') == 1
        category = note.get('category')

        if channel:
            self.notes.extend(self._make_slide_notes(
                note,
                bar,
                lane,
                width,
                critical=critical,
                channel=channel,
                decoration=_is_decoration_slide(note),
            ))
        elif category == 0:
            self.notes.append(Tap(
                bar=bar,
                lane=lane,
                width=width,
                type=TapType.CRITICAL if critical else TapType.TAP,
            ))
        elif category == 3:
            self._append_directional(bar, lane, width, critical=critical, trend=False, direction=note.get('direction', 0))
        elif category == 4:
            self.notes.append(Tap(
                bar=bar,
                lane=lane,
                width=width,
                type=TapType.CRITICAL_TREND if critical else TapType.TREND,
            ))
        elif category == 8:
            self._append_directional(bar, lane, width, critical=critical, trend=True, direction=note.get('direction', 0))
        elif category in (1, 2, 5, 7, 9, 10, 11, 13):
            self.unknown_notes.append(note)
        else:
            self.unknown_notes.append(note)

    def _append_directional(
        self,
        bar: Fraction,
        lane: int,
        width: int,
        *,
        critical: bool,
        trend: bool,
        direction: int,
    ):
        tap_type = (
            TapType.CRITICAL_TREND if critical and trend else
            TapType.TREND if trend else
            TapType.CRITICAL if critical else
            TapType.TAP
        )
        self.notes.append(Tap(bar=bar, lane=lane, width=width, type=tap_type))
        self.notes.append(Directional(
            bar=bar,
            lane=lane,
            width=width,
            type=_directional_type(direction),
        ))

    def _make_slide_notes(
        self,
        note: dict[str, Any],
        bar: Fraction,
        lane: int,
        width: int,
        *,
        critical: bool,
        channel: int,
        decoration: bool,
    ) -> list[Note]:
        slide = Slide(
            bar=bar,
            lane=lane,
            width=width,
            type=_slide_type(note),
            channel=channel,
            decoration=decoration,
            directional=_line_directional(note, bar),
        )

        notes = _endpoint_notes(note, bar, lane, width, critical)
        if slide.type == SlideType.RELAY and note.get('isSkip'):
            slide.tap = next((note for note in notes if isinstance(note, Tap)), None) or Tap(
                bar=bar,
                lane=lane,
                width=width,
                type=TapType.CRITICAL if critical else TapType.TAP,
            )
            return [slide]

        return notes + [slide]


def _parse_meta(data: dict[str, Any]) -> Meta:
    info = data.get('userCustomMusicScoreInfoJson', {})
    return Meta(
        title=info.get('title') or data.get('title'),
        difficulty=data.get('musicDifficultyType'),
        playlevel=str(data.get('playLevel')) if data.get('playLevel') is not None else None,
        songid=str(data.get('musicId')) if data.get('musicId') is not None else None,
    )


def _merge_events_by_bar(events: list[Event]) -> list[Event]:
    merged: dict[Fraction, Event] = {}
    for event in sorted(events):
        if event.bar in merged:
            merged[event.bar] = merged[event.bar] | event
        else:
            merged[event.bar] = event

    return list(merged.values())


def _parse_bar_length(value: Any) -> Fraction:
    if isinstance(value, str) and '/' in value:
        numerator, denominator = value.split('/', 1)
        return Fraction(int(numerator) * 4, int(denominator))

    return Fraction(value)


def _lane(note: dict[str, Any]) -> int:
    return int(note.get('laneStart', 0)) + 2


def _width(note: dict[str, Any]) -> int:
    return max(1, int(note.get('laneEnd', 0)) - int(note.get('laneStart', 0)) + 1)


def _is_chain_start(note: dict[str, Any]) -> bool:
    return note.get('previousConnectionId') == -1 and note.get('nextConnectionId') != -1


def _is_decoration_slide(note: dict[str, Any]) -> bool:
    if note.get('category') in (9, 10, 11):
        return True

    return note.get('noteBaseType') in (10, 13, 14)


def _slide_type(note: dict[str, Any]) -> SlideType:
    if note.get('IsConnectedFirst'):
        return SlideType.START

    if note.get('IsConnectedLast'):
        return SlideType.END

    if note.get('category') == 13:
        return SlideType.INVISIBLE

    return SlideType.RELAY


def _endpoint_notes(note: dict[str, Any], bar: Fraction, lane: int, width: int, critical: bool) -> list[Note]:
    category = note.get('category')
    note_base_type = note.get('noteBaseType')

    if note_base_type in (1, 2):
        return [Tap(
            bar=bar,
            lane=lane,
            width=width,
            type=TapType.CRITICAL if critical else TapType.TAP,
        )]

    if note_base_type == 3:
        return [
            Tap(
                bar=bar,
                lane=lane,
                width=width,
                type=TapType.CRITICAL if critical else TapType.TAP,
            ),
            Directional(
                bar=bar,
                lane=lane,
                width=width,
                type=_directional_type(note.get('direction', 0)),
            ),
        ]

    if note_base_type in (9, 11):
        return [Tap(
            bar=bar,
            lane=lane,
            width=width,
            type=TapType.CRITICAL_TREND if critical else TapType.TREND,
        )]

    if note_base_type == 4:
        return [
            Tap(
                bar=bar,
                lane=lane,
                width=width,
                type=TapType.CRITICAL_TREND if critical else TapType.TREND,
            ),
            Directional(
                bar=bar,
                lane=lane,
                width=width,
                type=_directional_type(note.get('direction', 0)),
            ),
        ]

    if note_base_type == 12:
        return [Tap(
            bar=bar,
            lane=lane,
            width=width,
            type=TapType.CRITICAL_CANCEL if critical else TapType.CANCEL,
        )]

    if note_base_type in (5, 6, 10, 13, 14):
        return []

    if category in (0, 1):
        return [Tap(
            bar=bar,
            lane=lane,
            width=width,
            type=TapType.CRITICAL if critical else TapType.TAP,
        )]

    if category in (3, 8):
        trend = category == 8
        tap_type = (
            TapType.CRITICAL_TREND if critical and trend else
            TapType.TREND if trend else
            TapType.CRITICAL if critical else
            TapType.TAP
        )
        return [
            Tap(bar=bar, lane=lane, width=width, type=tap_type),
            Directional(bar=bar, lane=lane, width=width, type=_directional_type(note.get('direction', 0))),
        ]

    if category in (4, 7):
        return [Tap(
            bar=bar,
            lane=lane,
            width=width,
            type=TapType.CRITICAL_TREND if critical else TapType.TREND,
        )]

    if category == 5:
        return [Tap(
            bar=bar,
            lane=lane,
            width=width,
            type=TapType.CRITICAL_CANCEL if critical else TapType.CANCEL,
        )]

    return []


def _iter_chain(note: dict[str, Any], notes_by_id: dict[int, dict[str, Any]]):
    seen: set[int] = set()
    while note and note['id'] not in seen:
        seen.add(note['id'])
        yield note

        next_id = note.get('nextConnectionId', -1)
        note = notes_by_id.get(next_id) if next_id != -1 else None


def _directional_type(direction: int) -> DirectionalType:
    match direction:
        case 1:
            return DirectionalType.UPPER_LEFT
        case 2:
            return DirectionalType.UPPER_RIGHT
        case _:
            return DirectionalType.UP


def _line_directional(note: dict[str, Any], bar: Fraction) -> Directional | None:
    directional_type = _line_directional_type(note.get('noteLineType', 0))
    if directional_type is None:
        return None

    return Directional(
        bar=bar,
        lane=_lane(note),
        width=_width(note),
        type=directional_type,
    )


def _line_directional_type(note_line_type: int) -> DirectionalType | None:
    match note_line_type:
        case 1:
            return DirectionalType.LOWER_LEFT
        case 2:
            return DirectionalType.DOWN
        case _:
            return None
