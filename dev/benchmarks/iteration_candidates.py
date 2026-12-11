"""Full-engine experimental iterator variants for the M9 investigation.

Never imported by the runtime library. The candidate wrapper deliberately
keeps lifecycle in Python and uses the production slow-path implementation.
"""


def candidates(ProgIter, native=None):
    class Slotted(ProgIter):
        __slots__ = ('_iter_idx', '_next_measure_idx', 'finished')

    class PrivateSlots(ProgIter):
        __slots__ = ('_iter_idx', '_next_measure_idx')

    variants = {'private_slots': PrivateSlots, 'slots': Slotted}
    if native is not None:
        def iterate(self):
            if self.adjust and not self.homogeneous:
                yield from ProgIter._iterate(self)
                return
            if self._iteration_active:
                raise RuntimeError('ProgIter already has an active iterator')
            if self.finished:
                raise RuntimeError('ProgIter has finished; call reset() before reuse')
            self._iteration_active = True
            self._run_uses_iterable = True
            try:
                if not self.started:
                    self.begin()
                if self.finished:
                    return
                probe = (self._auto_probe if self.adjust and self.homogeneous == 'auto'
                         else self._frequency_probe)
                # Kernel owns source iteration and resume-time accounting,
                # never the status transition or the presentation callbacks.
                gen = iter(self.iterable)
                yield from native.Kernel(self, gen, probe,
                                         direct=self._direct_probe)
                if self.finished:
                    return
            except BaseException as error:
                self._finish_after_exception(error)
                raise
            else:
                self._source_exhausted = True
                self.end()
            finally:
                self._iteration_active = False

        class NativeAttrs(ProgIter):
            _direct_probe = False
            _iterate = iterate

        class NativeSlots(native.NativeState, ProgIter):
            _direct_probe = True
            _iterate = iterate

        class NativeInts(native.NativeIntState, ProgIter):
            _direct_probe = True
            _iterate = iterate

        variants.update(native_attrs=NativeAttrs, native_slots=NativeSlots,
                        native_ints=NativeInts)
    return variants
