# 0007: Agent loop, budgets and the policy gate

## Decision

The review agent uses native tool calling over an OpenAI-compatible chat endpoint (`LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`). The loop is async. Each turn the model either asks for tools or sends its final answer. Tool calls go to the read-only MCP server from decision 0006 through an MCP client over stdio, and only the three known tool names are passed on. The server is started without the model key, so it cannot see it.

The loop stops at four budgets: 8 model turns, 12 tool calls, 20,000 tokens and 90 seconds. The first one reached ends the run with status `BUDGET_EXCEEDED`. The token budget is checked before each new turn, so a final answer that arrives over the limit is still kept. If the provider does not report usage, tokens are estimated from the message size. A provider error ends the run with `LLM_ERROR`. A bad tool call (unknown name, arguments that are not a JSON object, a tool that raises, a result over 12,000 characters) is answered with an error result and the loop goes on. A reply that is not the expected JSON gets one repair turn, then the run ends with `BAD_ANSWER`.

The final answer is a JSON object with one review per difference: a label (`INTENDED`, `UNINTENDED` or `UNSURE`), a short reason and a summary. Ids that are not in the difference list are dropped, and the first review for an id wins.

The verdict is decided in code, from `env/policy.json`. Each rule can match on layer, change type and a regex on the target, and gives `INFO`, `WARN` or `FAIL`. The highest matching rule wins. A difference with no matching rule is `WARN`. The review can only make things stricter: `UNINTENDED` raises a difference by one step, and nothing the model says can lower a severity. The verdict is the worst severity over all differences. No differences means `PASS`. If the review did not finish, rules alone decide, the result is marked as a fallback, and a run that would be a plain `WARN` moves to the `FALLBACK_WARN` state.

## Why

A model reads text written by the pull request author, so it can be talked into saying anything. If its labels could lower a severity, one sentence in a pull request could turn a failing check green. With escalation only, the worst a successful injection can do is block a merge by mistake, which a person can see and fix. Four budgets stop a looping or slow model from using up a CI job. Keeping the policy in a JSON file lets a team change what fails without touching code.

## Options considered

- Prompt-only JSON actions instead of native tool calling: works on every provider, but it is not the standard tool-calling shape and needs a custom action parser.
- Let the model decide the verdict and only validate the shape: simpler, but one injected sentence decides the result.
- Steps and tokens only for budgets: simpler, but a slow provider could hold a CI job for minutes.

## Weak spots

- Nothing here has run against a real model. All loops are tested with a scripted model.
- A rule that does not match falls to `WARN`, so every intended change still shows as a warning. The review labels are shown but do not lower anything.
- Only the first 50 differences are shown to the model. Others are marked as not reviewed.
- The token count is the provider's own number or a rough estimate of one token per four characters.
- Database URLs are passed to the tool server as command line arguments, so they are visible in the process list on the CI machine.
