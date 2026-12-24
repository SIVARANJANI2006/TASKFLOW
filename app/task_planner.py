def create_task_plan(user_request):

    if not user_request.strip():
        return []

    tasks = [
        "Understand the task requirements.",
        "Divide the task into smaller activities.",
        "Collect the required information.",
        "Organize the information.",
        "Complete the main task.",
        "Review and verify the result.",
        "Prepare the final output."
    ]

    return tasks