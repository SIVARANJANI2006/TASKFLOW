from app.llm_engine import ask_claude

print("================================")
print(" INTELLIGENT TASK AUTOMATION")
print("================================")

try:
    response = ask_claude(
        "Hello Claude! Introduce yourself."
    )

    print("\nClaude AI Response:")
    print(response)

except Exception as e:
    print("\nError:")
    print(e)