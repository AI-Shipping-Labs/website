def is_recording_intake_post(request):
    """The machine-to-machine route can receive a strictly read-only POST."""
    return request.method == 'POST' and request.path_info == '/api/recording-intake'
