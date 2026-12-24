import streamlit as st
from google import genai


def ask_claude(prompt):
    """Generate a task plan using Gemini API."""

    if not prompt.strip():
        return "Please enter a task."

    try:
        api_key = st.secrets["GEMINI_API_KEY"]

        client = genai.Client(api_key=api_key)

        response = client.models.generate_content(
            model="gemini-3.8-flash",
            contents=f"""
            You are an intelligent task automation assistant.

            Create a clear, step-by-step task plan for:

            {prompt}

            Include smaller activities and a final result.
            """
        )

        return response.text

    except Exception as e:
        return f"Gemini API Error: {e}"