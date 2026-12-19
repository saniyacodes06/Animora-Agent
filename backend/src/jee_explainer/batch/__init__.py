"""Animora Batch Pipeline: raw question -> tag -> solve -> script -> scene plan, every model call sent through
Anthropic's Message Batches API (half price). See docs/batch_pipeline.md.

How it works without rewriting the pipeline: the normal stages run against a ReplayClient. A call whose answer
is already in the job's store returns it; a new call is recorded and the stage stops. All recorded calls of all
questions go out as one batch, the answers land in the store, and the stages run again, one step further each
round, until nothing is left to ask.
"""
