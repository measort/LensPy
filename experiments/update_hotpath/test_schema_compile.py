"""Compare strict/relaxed validation sequences using the pinned public stack."""

import unittest
from contextlib import nullcontext
from unittest.mock import patch

from nbformat import ValidationError, validator

from schema_compile import RelaxedCompileReuse


def validation_sequence(context):
    outcomes = []
    with patch.dict(validator.validators, clear=True), context:
        for minor, relaxed in (
            (5, False),
            (5, True),
            (5, False),
            (6, False),
            (4, True),
            (5, True),
        ):
            doc = {
                "nbformat": 4,
                "nbformat_minor": minor,
                "cells": [],
                "metadata": {},
                "extra": True,
            }
            try:
                validator.validate(doc, relax_add_props=relaxed)
            except ValidationError as error:
                outcomes.append(
                    (
                        type(error),
                        error.message,
                        list(error.path),
                        list(error.schema_path),
                    )
                )
            else:
                outcomes.append("accepted")
    return outcomes


class CompileReuseTests(unittest.TestCase):
    def test_interleaved_validation_modes_match_the_original_registry(self):
        expected = validation_sequence(nullcontext())
        self.assertNotEqual(expected[0], "accepted")
        self.assertEqual(expected[1], "accepted")
        cache = RelaxedCompileReuse()
        self.assertEqual(validation_sequence(cache.activate()), expected)
        self.assertGreater(cache.report()["fallbacks"], 0)
        self.assertEqual(cache.report()["entries"], 1)
